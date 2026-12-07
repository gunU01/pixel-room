#!/usr/bin/env python3
"""Local YouTube-to-Canvas prototype. Python stdlib + yt-dlp + ffmpeg."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / '.cache'
CACHE.mkdir(parents=True, exist_ok=True)
PORT = int(os.environ.get('PORT', '8765'))
LOCK = threading.Lock()
JOBS = {}
VIDEO_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')


def video_id(value):
    parsed = urlparse(value)
    if parsed.scheme != 'https':
        raise ValueError('https 유튜브 링크를 입력해 주세요.')
    host = parsed.hostname
    if host == 'youtu.be':
        candidate = parsed.path.strip('/')
    elif host in ('youtube.com', 'www.youtube.com', 'm.youtube.com'):
        parts = parsed.path.strip('/').split('/')
        candidate = (parse_qs(parsed.query).get('v', [''])[0] if parsed.path == '/watch'
                     else parts[1] if len(parts) == 2 and parts[0] in ('shorts', 'embed', 'live') else '')
    else:
        candidate = ''
    if not VIDEO_ID.fullmatch(candidate):
        raise ValueError('올바른 유튜브 영상 링크를 입력해 주세요.')
    return candidate


def prepare(vid):
    destination = CACHE / f'{vid}.mp4'
    try:
        if not shutil.which('yt-dlp') or not shutil.which('ffmpeg'):
            raise ValueError('yt-dlp와 ffmpeg를 설치한 뒤 다시 실행해 주세요.')
        if not destination.exists():
            with (CACHE / f'{vid}.log').open('w') as log:
                result = subprocess.run([
                    'yt-dlp', '--no-playlist', '--no-warnings', '--no-progress',
                    '--socket-timeout', '20', '--retries', '2', '--max-filesize', '150M',
                    '--match-filters', 'duration <= 600 & !is_live',
                    '-f', 'bestvideo[height<=720][vcodec^=avc1]+bestaudio[ext=m4a]/best[ext=mp4]',
                    '--merge-output-format', 'mp4', '--write-info-json',
                    '-o', str(destination), '--', f'https://youtu.be/{vid}',
                ], stdout=log, stderr=log, timeout=240)
            if result.returncode or not destination.exists():
                details = (CACHE / f'{vid}.log').read_text(errors='replace')
                if 'not a bot' in details:
                    raise ValueError('유튜브에서 연결을 잠시 제한했어요. 잠시 뒤 다시 시도해 주세요.')
                raise ValueError('영상을 준비하지 못했어요. 공개된 10분 이하 영상인지 확인해 주세요. 상세 내용은 .cache의 로그에 있어요.')
        info_path = CACHE / f'{vid}.info.json'
        info = json.loads(info_path.read_text()) if info_path.exists() else {}
        with LOCK:
            JOBS[vid] = {'state': 'ready', 'id': vid, 'title': info.get('title', vid),
                         'src': f'/media/{vid}.mp4'}
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        with LOCK:
            JOBS[vid] = {'state': 'error', 'message': str(error)}


class Handler(BaseHTTPRequestHandler):
    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != '/api/prepare':
            return self.send_json({'message': 'Not found'}, 404)
        origin = self.headers.get('Origin')
        if origin and origin not in (f'http://127.0.0.1:{PORT}', f'http://localhost:{PORT}'):
            return self.send_json({'message': 'Origin rejected'}, 403)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 4096 or self.headers.get_content_type() != 'application/json':
                raise ValueError('잘못된 요청입니다.')
            vid = video_id(json.loads(self.rfile.read(length)).get('url', ''))
        except (ValueError, TypeError, AttributeError):
            return self.send_json({'message': '올바른 https 유튜브 링크를 입력해 주세요.'}, 400)
        with LOCK:
            if JOBS.get(vid, {}).get('state') == 'loading':
                return self.send_json({'id': vid, 'state': 'loading'}, 202)
            if any(job.get('state') == 'loading' for job in JOBS.values()):
                return self.send_json({'message': '다른 영상을 준비 중이에요. 잠시 뒤 다시 시도해 주세요.'}, 409)
            JOBS[vid] = {'state': 'loading', 'id': vid}
        threading.Thread(target=prepare, args=(vid,), daemon=True).start()
        self.send_json({'id': vid, 'state': 'loading'}, 202)

    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith('/api/status/'):
            with LOCK:
                state = dict(JOBS.get(path.rsplit('/', 1)[-1], {'state': 'missing'}))
            return self.send_json(state)
        if path in ('/', '/app.js', '/style.css'):
            filename, content_type = {'/': ('index.html', 'text/html; charset=utf-8'),
                '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
                '/style.css': ('style.css', 'text/css; charset=utf-8')}[path]
            body = (ROOT / filename).read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-cache')
            self.end_headers()
            return self.wfile.write(body)
        match = re.fullmatch(r'/media/([A-Za-z0-9_-]{11})\.mp4', path)
        if not match:
            return self.send_error(404)
        file = CACHE / f'{match[1]}.mp4'
        if not file.exists():
            return self.send_error(404)
        size = file.stat().st_size
        start, end = 0, size - 1
        header = self.headers.get('Range')
        if header:
            match = re.fullmatch(r'bytes=(\d*)-(\d*)', header)
            if not match or not any(match.groups()):
                return self.range_error(size)
            if match[1]:
                start = int(match[1])
                end = min(int(match[2]), end) if match[2] else end
            else:
                start = max(0, size - int(match[2]))
            if start > end or start >= size:
                return self.range_error(size)
        self.send_response(206 if header else 200)
        self.send_header('Content-Type', 'video/mp4')
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(end - start + 1))
        if header:
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        self.end_headers()
        try:
            with file.open('rb') as stream:
                stream.seek(start)
                remaining = end - start + 1
                while remaining:
                    chunk = stream.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def range_error(self, size):
        self.send_response(416)
        self.send_header('Content-Range', f'bytes */{size}')
        self.send_header('Content-Length', '0')
        self.end_headers()


if __name__ == '__main__':
    print(f'Pixel Room: http://127.0.0.1:{PORT}', flush=True)
    ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
