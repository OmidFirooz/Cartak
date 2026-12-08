// Card credentials have no embedded delimiters or newlines. Keep them as strings
// throughout the preview so leading zeroes survive the import.
(() => {
  const form = document.getElementById('batch-form');
  if (!form || !window.TextDecoder || !Blob.prototype.arrayBuffer) return;
  function parse(text) {
    const lines = text.replace(/^\uFEFF/, '').split(/\r\n|\n|\r/).filter(line => line.trim());
    const fields = line => line.split(',').map(v => v.trim().replace(/^"([^"]*)"$/, '$1'));
    const header = fields(lines.shift() || '');
    const keys = ['username', 'password', 'serial_number'];
    if (header.length !== 3 || !keys.every(key => header.includes(key)))
      throw Error('Use the CSV header username,password,serial_number.');
    if (!lines.length) throw Error('The file has a header but no cards.');
    const seen = new Set();
    return lines.map((line, i) => {
      const values = fields(line);
      const ordered = keys.map(key => values[header.indexOf(key)] || '');
      const normalized = ordered.map(v => v.replace(/[۰-۹٠-٩]/g, c => String(c.charCodeAt(0) & 15)));
      if (values.length !== 3 || !normalized.every((v,k) => (k === 2 ? /^[\w.-]{2,40}$/ : /^[\w.-]{3,40}$/).test(v)))
        throw Error('Check card ' + (i + 1) + ' for a missing or invalid value.');
      if (seen.has(normalized[0])) throw Error('Card ' + (i + 1) + ' repeats a username in this file.');
      seen.add(normalized[0]);
      return ordered.join(' ');
    });
  }
  form.querySelectorAll('.batch-line').forEach(row => {
    const file = row.querySelector('input[type=file]');
    const text = row.querySelector('textarea');
    const qty = row.querySelector('.quantity');
    const result = row.querySelector('.csv-result');
    let version = 0;
    function recount() {
      const n = text.value.split(/\r?\n/).filter(s => s.trim()).length;
      qty.value = n || '';
      return n;
    }
    text.addEventListener('input', () => {
      version++;
      file.value = '';
      file.setCustomValidity('');
      result.removeAttribute('data-error');
      result.textContent = recount() + ' card lines entered.';
    });
    file.addEventListener('change', async () => {
      const id = ++version;
      const chosen = file.files[0];
      file.setCustomValidity('');
      result.removeAttribute('data-error');
      if (!chosen) { result.textContent = 'Card details unchanged.'; return; }
      file.setCustomValidity('Please wait for the CSV preview.');
      result.textContent = 'Reading cards…';
      try {
        if (chosen.size > 180000) throw Error('Choose a CSV of 180 KB or less.');
        const bytes = await chosen.arrayBuffer();
        if (id !== version) return;
        let decoded;
        try { decoded = new TextDecoder('utf-8', {fatal:true}).decode(bytes); }
        catch { throw Error('Save the CSV as UTF-8 and choose it again.'); }
        const lines = parse(decoded);
        text.value = lines.join('\n');
        recount();
        file.value = ''; // The editable preview is the single source submitted to Django.
        file.setCustomValidity('');
        result.textContent = chosen.name + ' · ' + lines.length + ' cards loaded. Review or edit them below.';
        qty.dispatchEvent(new Event('input', {bubbles:true}));
      } catch (err) {
        if (id !== version) return;
        result.setAttribute('data-error', '');
        result.textContent = err.message + ' No card details were changed. Choose another CSV or edit the details.';
        file.setCustomValidity(result.textContent);
      }
    });
  });
})();
