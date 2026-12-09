for (const group of document.querySelectorAll('.selection')) {
  const checks = [...group.querySelectorAll('[name=selected]')];
  const all = group.querySelector('[data-select-all]');
  const button = group.querySelector('button[type=submit], .selection-bar button');
  function sync() {
    const count = checks.filter(box => box.checked).length;
    group.querySelector('output').textContent = count + ' selected';
    button.disabled = count === 0;
    all.checked = count > 0 && count === checks.length;
    all.indeterminate = count > 0 && count < checks.length;
  }
  group.addEventListener('change', event => {
    if (event.target === all) checks.forEach(box => box.checked = all.checked);
    sync();
  });
  group.addEventListener('submit', event => {
    if (event.target.matches('form.selection') && event.target.elements.action.value === 'delete' &&
        !confirm('Permanently delete the selected cards and remove their purchase costs from stock?')) {
      event.preventDefault();
    }
  });
  sync();
}
