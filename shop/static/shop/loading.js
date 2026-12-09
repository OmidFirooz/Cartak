(() => {
  const busyForms = new Set();
  function mark(control) {
    if (!control) return;
    control.classList.add('is-loading');
    control.setAttribute('aria-busy', 'true');
  }
  function reset() {
    for (const control of document.querySelectorAll('.is-loading')) {
      control.classList.remove('is-loading');
      control.removeAttribute('aria-busy');
    }
    busyForms.clear();
  }
  function brieflyMark(control) {
    mark(control);
    setTimeout(() => {
      control.classList.remove('is-loading');
      control.removeAttribute('aria-busy');
    }, 450);
  }
  document.addEventListener('cartak-handoff', event => brieflyMark(event.target));
  document.addEventListener('submit', event => {
    if (event.defaultPrevented) return;
    if (busyForms.has(event.target)) {
      event.preventDefault();
      return;
    }
    busyForms.add(event.target);
    // Disabling the submitter would drop its action value from the form.
    mark(event.submitter || event.target.querySelector('button[type=submit],button:not([type])'));
  });
  document.addEventListener('click', event => {
    const button = event.target.closest('button[type=button]');
    if (button && !button.disabled && button.id !== 'downloadCardBtn') {
      brieflyMark(button);
      return;
    }
    const link = event.target.closest('a.btn, .row-actions a, .nav a');
    if (!link || event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey ||
        event.altKey || link.target || link.hasAttribute('download') || link.origin !== location.origin ||
        link.getAttribute('href')?.startsWith('#')) return;
    mark(link);
  });
  window.addEventListener('pageshow', reset);
})();
