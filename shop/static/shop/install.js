(() => {
  if (!window.isSecureContext || !('serviceWorker' in navigator)) return;
  navigator.serviceWorker.register('/service-worker.js').catch(() => {});
  const button = document.getElementById('install-app');
  const standalone = window.matchMedia('(display-mode: standalone)');
  const ios = /iPad|iPhone|iPod/.test(navigator.userAgent) ||
    (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  let pending, installed = navigator.standalone || standalone.matches;
  function update() { button.hidden = installed || !(pending || ios); }
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    pending = event;
    update();
  });
  button.addEventListener('click', async () => {
    if (pending) {
      const event = pending;
      pending = null;
      update();
      await event.prompt();
    } else if (ios) {
      window.alert(button.dataset.iosHelp);
    }
  });
  window.addEventListener('appinstalled', () => { installed = true; pending = null; update(); });
  update();
})();
