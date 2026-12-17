(() => {
  'use strict';
  const root = document.getElementById('quickStock');
  if (!root) return;
  const rows = Array.from(root.querySelectorAll('[data-qs-row]'));
  const search = document.getElementById('qsSearch');
  const pending = document.getElementById('qsPending');
  const saveAll = document.getElementById('qsSaveAll');
  const summary = document.getElementById('qsSummary');
  const footer = document.getElementById('qsFooter');
  const csrf = root.querySelector('[name=csrfmiddlewaretoken]').value;
  const reason = document.getElementById('qsReason');
  let busy = false;
  const fields = row => Array.from(row.querySelectorAll('[data-qs-count]'));
  const dirty = row => fields(row).some(input => input.value !== '' || input.validity.badInput);
  const display = n => Number(n.toFixed(6)).toLocaleString('en-US', {maximumFractionDigits: 6});
  function read(row) {
    const counts = {};
    let total = 0;
    let valid = true;
    fields(row).forEach(input => {
      if (!input.validity.valid) valid = false;
      if (input.value === '') return;
      counts[input.dataset.qsCount] = input.value;
      total += Number(input.value) * Number(input.dataset.factor);
    });
    return {counts, total, valid: valid && Number.isFinite(total) && Math.abs(total * 1000 - Math.round(total * 1000)) < 0.0001};
  }
  function status(row, message, kind = '') {
    const el = row.querySelector('[data-qs-status]');
    el.textContent = message;
    el.dataset.kind = kind;
  }
  function refresh(row) {
    const entry = read(row);
    const changed = dirty(row);
    row.querySelector('[data-qs-total]').textContent = changed && entry.valid ? display(entry.total) : '—';
    row.querySelector('[data-qs-diff]').textContent = changed && entry.valid ? `Diff: ${display(entry.total - Number(row.dataset.current))}` : '';
    row.querySelector('[data-qs-cost-wrap]').hidden = row.dataset.cost !== '' || !changed || !entry.valid || entry.total <= Number(row.dataset.current);
    row.querySelector('[data-qs-save]').disabled = busy || !changed || !entry.valid;
  }
  function refreshAll() {
    const q = search.value.trim().toLowerCase();
    let visible = 0, unsaved = 0;
    rows.forEach(row => {
      if (dirty(row)) unsaved++;
      row.hidden = !row.dataset.search.toLowerCase().includes(q) || (pending.checked && !dirty(row));
      if (!row.hidden) visible++;
      refresh(row);
    });
    summary.textContent = `${visible} / ${rows.length} products · ${unsaved} unsaved`;
    saveAll.disabled = busy || unsaved === 0;
  }
  function lock(value) {
    busy = value;
    rows.forEach(row => row.querySelectorAll('input').forEach(input => { input.disabled = value; }));
    reason.disabled = value;
    refreshAll();
  }
  async function save(row, entry) {
    if (!entry.valid || !Object.keys(entry.counts).length) {
      status(row, 'Enter a valid count.', 'error'); return false;
    }
    status(row, 'Saving…');
    try {
      const res = await fetch(row.dataset.url, {method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json', 'X-CSRFToken':csrf}, body:JSON.stringify({token:row.dataset.token, counts:entry.counts, cost:row.querySelector('[data-qs-cost]').value, reason:reason.value})});
      if (res.redirected || !(res.headers.get('content-type') || '').includes('application/json')) throw new Error('Session or server error. Check stock before retrying.');
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Could not save.');
      row.dataset.current = data.current;
      row.dataset.token = data.token;
      row.querySelector('[data-qs-current]').textContent = data.current;
      fields(row).forEach(input => {input.value = ''; if (input.dataset.qsCount === 'base') input.placeholder = data.current;});
      row.querySelector('[data-qs-cost]').value = '';
      row.dataset.cost = data.cost;
      status(row, data.changed ? 'Saved ✓' : 'Count matches ✓', 'success');
      return true;
    } catch (error) {
      status(row, error.message || 'Save failed. Check stock before retrying.', 'error');
      return false;
    }
  }
  rows.forEach(row => {
    fields(row).forEach(input => input.addEventListener('input', () => { status(row, ''); refreshAll(); }));
    row.querySelector('[data-qs-save]').addEventListener('click', async () => {
      if (busy) return;
      const entry = read(row);
      lock(true);
      try { const ok = await save(row, entry); footer.textContent = ok ? 'Row saved. Continue counting.' : 'Row not saved. Review the message.'; }
      finally {lock(false);}
    });
  });
  search.addEventListener('input', refreshAll);
  pending.addEventListener('change', refreshAll);
  saveAll.addEventListener('click', async () => {
    if (busy) return;
    const queue = rows.filter(dirty);
    if (!queue.length || !window.confirm(`Save ${queue.length} entered counts, including rows hidden by search? Blank rows will not change.`)) return;
    const entries = queue.map(row => read(row));
    lock(true);
    let success = 0;
    try {
      for (let i = 0; i < queue.length; i++) {
        footer.textContent = `Saving ${i + 1} of ${queue.length} (successful: ${success})…`;
        if (await save(queue[i], entries[i])) success++;
      }
      footer.textContent = `${success} saved or matched; ${queue.length-success} not saved. Review unsaved rows.`;
    } finally {lock(false);}
  });
  window.addEventListener('beforeunload', e => {if (busy || rows.some(dirty)) {e.preventDefault(); e.returnValue = '';}});
  refreshAll();
})();
