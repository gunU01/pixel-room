const $ = (id) => document.getElementById(id);
const video = $('video'), canvas = $('screen'), ctx = canvas.getContext('2d');
const tiny = document.createElement('canvas'), small = tiny.getContext('2d');
let original = false, frameHandle = null, hideTimer;
const clock = (t) => `${Math.floor((t || 0) / 60)}:${String(Math.floor((t || 0) % 60)).padStart(2, '0')}`;

function resize() {
  // One output pixel per CSS pixel keeps fullscreen processing inexpensive.
  canvas.width = innerWidth;
  canvas.height = innerHeight;
  draw();
}
function draw() {
  if (video.readyState < 2) return;
  const scale = Math.min(canvas.width / video.videoWidth, canvas.height / video.videoHeight);
  const width = Math.max(1, Math.round(video.videoWidth * scale));
  const height = Math.max(1, Math.round(video.videoHeight * scale));
  const block = Math.min(48, Math.max(2, Number($('pixels').value) || 12));
  tiny.width = original ? video.videoWidth : Math.max(1, Math.round(width / block));
  tiny.height = original ? video.videoHeight : Math.max(1, Math.round(height / block));
  small.drawImage(video, 0, 0, tiny.width, tiny.height);
  ctx.fillStyle = '#111214';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.imageSmoothingEnabled = original;
  ctx.drawImage(tiny, (canvas.width - width) / 2, (canvas.height - height) / 2, width, height);
}
function tick() {
  draw();
  if (!video.paused) schedule(); else frameHandle = null;
}
function schedule() {
  frameHandle = video.requestVideoFrameCallback ? video.requestVideoFrameCallback(tick) : requestAnimationFrame(tick);
}
function cancelFrame() {
  if (frameHandle === null) return;
  if (video.cancelVideoFrameCallback) video.cancelVideoFrameCallback(frameHandle); else cancelAnimationFrame(frameHandle);
  frameHandle = null;
}
function iconState(id, active, label) {
  const button = $(id);
  button.dataset.active = String(active);
  button.setAttribute('aria-label', label);
  button.title = label;
}
video.addEventListener('play', () => { iconState('play', true, '일시 정지'); cancelFrame(); schedule(); reveal(); });
video.addEventListener('pause', () => { iconState('play', false, '재생'); reveal(); });
video.addEventListener('loadeddata', draw);
video.addEventListener('seeked', draw);
video.addEventListener('timeupdate', () => {
  $('time').textContent = clock(video.currentTime);
  $('duration').textContent = clock(video.duration);
  $('seek').value = video.duration ? video.currentTime / video.duration * 100 : 0;
});
video.addEventListener('error', () => { $('playback-status').textContent = '영상을 재생하지 못했어요. 링크 변경을 눌러 다시 시도해 주세요.'; });
async function play() {
  try { await video.play(); $('playback-status').textContent = ''; }
  catch { $('playback-status').textContent = '재생 버튼을 눌러 시작해 주세요.'; reveal(); }
}
$('play').onclick = () => video.paused ? play() : video.pause();
function pixelSize(value) {
  $('pixels').value = Math.min(48, Math.max(2, Math.round(Number(value) || 12)));
  draw();
}
$('pixels').oninput = draw;
$('pixels').onchange = () => pixelSize($('pixels').value);
$('pixel-less').onclick = () => pixelSize(Number($('pixels').value) - 2);
$('pixel-more').onclick = () => pixelSize(Number($('pixels').value) + 2);
$('seek').oninput = () => { if (Number.isFinite(video.duration)) video.currentTime = Number($('seek').value) / 100 * video.duration; };
$('original').onclick = () => {
  original = !original;
  $('original').setAttribute('aria-checked', String(!original));
  for (const id of ['pixels', 'pixel-less', 'pixel-more']) $(id).disabled = original;
  document.querySelector('.pixel-label').classList.toggle('is-disabled', original);
  draw();
};
$('mute').onclick = () => { video.muted = !video.muted; iconState('mute', video.muted, video.muted ? '소리 켜기' : '음소거'); };
$('fullscreen').onclick = async () => {
  try { if (document.fullscreenElement) await document.exitFullscreen(); else await $('room').requestFullscreen(); }
  catch { $('playback-status').textContent = '이 브라우저에서는 전체 화면을 지원하지 않아요.'; }
};
document.addEventListener('fullscreenchange', () => { iconState('fullscreen', !!document.fullscreenElement, document.fullscreenElement ? '전체 화면 해제' : '전체 화면'); resize(); });
$('change').onclick = () => {
  video.pause();
  document.body.classList.remove('playing', 'quiet');
  $('intro').hidden = false;
  $('controls').hidden = true;
  $('playback-status').textContent = '';
  $('status').classList.remove('error');
  $('status').textContent = '새 링크를 입력해 주세요.';
  $('url').focus();
};
function reveal() {
  document.body.classList.remove('quiet');
  clearTimeout(hideTimer);
  if (!video.paused && $('intro').hidden) hideTimer = setTimeout(() => {
    if (!$('controls').contains(document.activeElement) && !document.querySelector('header').contains(document.activeElement)) document.body.classList.add('quiet');
  }, 3500);
}
document.addEventListener('pointermove', reveal);
document.addEventListener('pointerdown', reveal);
document.addEventListener('focusin', reveal);
document.addEventListener('keydown', (event) => {
  reveal();
  if (event.code === 'Space' && event.target === document.body && video.src) { event.preventDefault(); $('play').click(); }
});
$('load-form').onsubmit = async (event) => {
  event.preventDefault();
  $('load').disabled = true;
  $('load-form').setAttribute('aria-busy', 'true');
  $('status').classList.remove('error');
  $('status').textContent = '영상 준비 중…';
  try {
    const response = await fetch('/api/prepare', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({url: $('url').value}) });
    const job = await response.json();
    if (!response.ok) throw new Error(job.message);
    const deadline = Date.now() + 250000;
    while (true) {
      if (Date.now() > deadline) throw new Error('준비 시간이 초과됐어요. 다시 시도해 주세요.');
      const status = await fetch(`/api/status/${job.id}`);
      if (!status.ok) throw new Error('영상 준비 상태를 확인하지 못했어요.');
      const data = await status.json();
      if (data.state === 'error') throw new Error(data.message);
      if (data.state === 'ready') {
        video.src = data.src;
        $('title').textContent = data.title;
        $('intro').hidden = true;
        $('controls').hidden = false;
        document.body.classList.add('playing');
        $('status').textContent = '준비 완료';
        await play();
        $('load').blur();
        reveal();
        break;
      }
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
  } catch (error) { $('status').textContent = error.message; $('status').classList.add('error'); }
  finally { $('load').disabled = false; $('load-form').setAttribute('aria-busy', 'false'); }
};
addEventListener('resize', resize);
resize();
