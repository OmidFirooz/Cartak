(() => {
  const form = document.getElementById('batch-form');
  if (!form) return;
  const normalize = value => value.trim().replace(/[۰-۹٠-٩]/g, c => String(c.charCodeAt(0) & 15));
  const valid = value => /^[A-Za-z0-9._-]{3,40}$/.test(normalize(value));

  function parseCsv(content) {
    const lines = content.replace(/^\uFEFF/, '').split(/\r\n|\n|\r/).filter(line => line.trim());
    const fields = line => line.split(',').map(value => value.trim().replace(/^"([^"]*)"$/, '$1'));
    const header = fields(lines.shift() || '');
    const keys = ['username', 'password'];
    if (!keys.every(key => header.includes(key)) || new Set(header).size !== header.length ||
        header.some(key => ![...keys, 'serial_number'].includes(key))) {
      throw Error('Use the CSV header username,password.');
    }
    if (!lines.length) throw Error('The CSV has no cards.');
    return lines.map((line, index) => {
      const cells = fields(line);
      const pair = keys.map(key => cells[header.indexOf(key)] || '');
      if (cells.length !== header.length || !pair.every(valid)) throw Error('Check CSV card ' + (index + 1) + '.');
      return pair;
    });
  }

  for (const section of form.querySelectorAll('.batch-line')) {
    const source = section.querySelector('textarea');
    if (!source) continue;
    const editor = section.querySelector('.credential-editor');
    const list = editor.querySelector('ol');
    const draft = [...editor.querySelectorAll('.card-draft input')];
    const quantity = section.querySelector('.quantity');
    const file = section.querySelector('[type=file]');
    const notice = section.querySelector('.csv-result');
    let version = 0;
    quantity.readOnly = true;
    source.parentElement.hidden = true;
    editor.hidden = false;

    const inputs = row => [...row.querySelectorAll('input')];
    function sync() {
      const pairs = [...list.children].map(row => inputs(row).map(input => input.value));
      source.value = pairs.map(pair => pair.join(' ')).join('\n');
      quantity.value = pairs.length || '';
      section.closest('details').querySelector('.package-count').textContent = pairs.length ? ' · ' + pairs.length : '';
      quantity.dispatchEvent(new Event('input', {bubbles:true}));
    }
    function append(pair) {
      const fragment = editor.querySelector('template').content.cloneNode(true);
      inputs(fragment).forEach((input, i) => { input.value = pair[i] || ''; });
      list.append(fragment);
    }
    function addDraft() {
      for (const input of draft) {
        input.value = normalize(input.value);
        if (!valid(input.value)) {
          input.setCustomValidity('Use 3–40 letters, digits, dots, hyphens or underscores.');
          section.closest('details').open = true;
          input.reportValidity();
          return false;
        }
      }
      append(draft.map(input => input.value));
      draft.forEach(input => { input.value = ''; });
      sync();
      draft[0].focus();
      return true;
    }
    for (const line of source.value.split(/\r?\n/).filter(line => line.trim())) {
      append(line.trim().split(/[\s,;:|]+/));
    }
    sync();
    editor.querySelector('[data-add]').onclick = addDraft;
    editor.addEventListener('input', event => {
      const invalidValue = list.contains(event.target) && !valid(event.target.value);
      event.target.setCustomValidity(invalidValue ? 'Use 3–40 letters, digits, dots, hyphens or underscores.' : '');
      version++;
      file.value = '';
      file.setCustomValidity('');
      notice.removeAttribute('data-error');
      notice.textContent = '';
      if (list.contains(event.target)) sync();
    });
    list.addEventListener('click', event => {
      if (event.target.closest('[data-remove]')) {
        event.target.closest('li').remove();
        sync();
      }
    });
    draft.forEach(input => input.addEventListener('keydown', event => {
      if (event.key === 'Enter') { event.preventDefault(); addDraft(); }
    }));
    form.addEventListener('submit', event => {
      if (draft.some(input => input.value) && !addDraft()) event.preventDefault();
    });
    file.addEventListener('change', async () => {
      const revision = ++version;
      const chosen = file.files[0];
      file.setCustomValidity('');
      if (!chosen) return;
      file.setCustomValidity('Wait for the file to finish loading.');
      try {
        if (chosen.size > 180000) throw Error('Choose a UTF-8 CSV of 180 KB or less.');
        const content = new TextDecoder('utf-8', {fatal:true}).decode(await chosen.arrayBuffer());
        if (revision !== version) return;
        const pairs = parseCsv(content);
        const seen = new Set([...list.children].map(row => normalize(inputs(row)[0].value)));
        for (const [username] of pairs) {
          const key = normalize(username);
          if (seen.has(key)) throw Error('Duplicate username. No rows added.');
          seen.add(key);
        }
        pairs.forEach(append);
        sync();
        notice.removeAttribute('data-error');
        notice.textContent = pairs.length + ' cards added from ' + chosen.name;
        file.value = '';
        file.setCustomValidity('');
      } catch (error) {
        if (revision !== version) return;
        notice.setAttribute('data-error', '');
        notice.textContent = error.message;
        file.setCustomValidity(error.message);
      }
    });
  }
  form.addEventListener('invalid', event => {
    const details = event.target.closest('details');
    if (details) details.open = true;
  }, true);
})();
