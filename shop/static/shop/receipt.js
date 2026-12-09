(() => {
  const card = document.getElementById('cardReceipt');
  if (!card) return;
  for (const text of card.querySelectorAll('[data-fit]')) {
    if (text.getComputedTextLength() > Number(text.dataset.fit)) {
      text.setAttribute('textLength', text.dataset.fit);
      text.setAttribute('lengthAdjust', 'spacingAndGlyphs');
    }
  }
  const status = document.getElementById('copy-status');
  document.querySelectorAll('[data-copy]').forEach(button => {
    button.onclick = async () => {
      const field = document.getElementById(button.dataset.copy);
      try {
        await navigator.clipboard.writeText(field.textContent);
        status.textContent = status.dataset.success;
      } catch {
        const range = document.createRange();
        range.selectNodeContents(field);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        if (document.execCommand('copy')) status.textContent = status.dataset.success;
      }
    };
  });
  const download = document.getElementById('downloadCardBtn');
  download.onclick = async () => {
    download.disabled = true;
    download.setAttribute('aria-busy', 'true');
    const xml = new XMLSerializer().serializeToString(card);
    const svgUrl = URL.createObjectURL(new Blob([xml], {type:'image/svg+xml;charset=utf-8'}));
    try {
      const img = new Image();
      img.src = svgUrl;
      await img.decode();
      const canvas = document.createElement('canvas');
      canvas.width = 1680;
      canvas.height = 1040;
      canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
      const png = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
      if (!png) throw Error();
      const link = document.createElement('a');
      link.href = URL.createObjectURL(png);
      link.download = 'Cartak-' + document.getElementById('sr').textContent + '.png';
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    } catch {
      status.textContent = download.dataset.error;
    } finally {
      URL.revokeObjectURL(svgUrl);
      download.disabled = false;
      download.removeAttribute('aria-busy');
    }
  };
})();
