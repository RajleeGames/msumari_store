(() => {
  'use strict';
  const vehicle = document.getElementById('gutaVehicle');
  if (vehicle) {
    const newWrap = document.getElementById('gutaNewVehicleWrap');
    const newField = document.getElementById('gutaNewVehicle');
    const driver = document.getElementById('gutaDriver');
    const syncVehicle = () => {
      const isNew = vehicle.value === '__new__';
      newWrap.hidden = !isNew;
      newField.disabled = !isNew;
      newField.required = isNew;
      driver.value = isNew ? '' : (vehicle.selectedOptions[0]?.dataset.driver || '');
    };
    vehicle.addEventListener('change', syncVehicle);
    syncVehicle();
  }
  const form = document.getElementById('gutaClose');
  if (!form) return;
  const data = document.getElementById('gutaCashData').dataset;
  const n = v => Number(v || 0);
  const cents = v => Math.round(n(v)*100);
  const fmt = v => v.toLocaleString('en-TZ', {minimumFractionDigits:0,maximumFractionDigits:2});
  const qfmt = v => v.toLocaleString('en-TZ', {minimumFractionDigits:0,maximumFractionDigits:3});
  const id = s => document.getElementById(s);
  const unit = id('gutaUnit');
  if (unit) {
    const quantity = id('gutaLoadQuantity');
    const loadButton = id('gutaLoadButton');
    const feedback = id('gutaStockFeedback');
    const checkStock = () => {
      const option = unit.selectedOptions[0];
      const selected = !!option?.value;
      const max = Number(option?.dataset.max || 0);
      const qty = Number(quantity.value || 0);
      const over = selected && (max <= 0 || qty > max);
      const invalidPrecision = selected && qty > 0 && Math.abs(qty*Number(option.dataset.conversion)*1000-Math.round(qty*Number(option.dataset.conversion)*1000)) > 1e-6;
      quantity.disabled = !selected || max <= 0;
      if (selected) quantity.max = String(max); else quantity.removeAttribute('max');
      feedback.textContent = !selected ? '' : over ? `Insufficient stock. Available: ${option.dataset.available}. Maximum: ${qfmt(max)} ${option.dataset.unit}.` : invalidPrecision ? 'Quantity is too precise for this stock unit.' : `Maximum load: ${qfmt(max)} ${option.dataset.unit}`;
      feedback.classList.toggle('guta-warning', over || invalidPrecision);
      quantity.setCustomValidity(over ? 'Insufficient stock in shop.' : invalidPrecision ? 'Quantity is too precise for this stock unit.' : '');
      loadButton.disabled = !selected || over || invalidPrecision || qty <= 0;
      id('gutaUnitPrice').textContent = selected ? `${fmt(n(option.dataset.price))} TZS / ${option.dataset.unit}` : '—';
      id('gutaLoadValue').textContent = selected ? `Estimated load value: ${fmt(cents(qty*n(option.dataset.price))/100)} TZS` : 'Select a product';
    };
    const showUnit = () => {
      const option = unit.selectedOptions[0];
      id('gutaUnitInfo').textContent = option?.value ? `Shop available: ${option.dataset.available} · Guta price: ${fmt(n(option.dataset.price))} TZS per selected unit` : 'Search by product name or unit.';
      checkStock();
    };
    unit.addEventListener('change', showUnit);
    quantity.addEventListener('input', checkStock);
    showUnit();
    // Existing shared product-search dropdown. Keep it within the visible viewport.
    const wrap = unit.nextElementSibling;
    if (wrap?.classList.contains('mfp-select')) {
      const button = wrap.querySelector('.mfp-select-button');
      const menu = wrap.querySelector('.mfp-select-menu');
      const position = () => {
        if (!wrap.classList.contains('open')) return;
        const r = button.getBoundingClientRect();
        const height = window.visualViewport?.height || window.innerHeight;
        const below = height - r.bottom - 12;
        const above = r.top - 12;
        const up = below < 220 && above > below;
        wrap.classList.toggle('guta-select-up', up);
        menu.style.maxHeight = `${Math.max(64,Math.min(300,up?above:below))}px`;
      };
      button.addEventListener('click', position);
      window.addEventListener('resize', position);
      window.addEventListener('scroll', position, true);
    }
  }
  function refresh() {
    let sales = 0;
    for (const row of form.querySelectorAll('[data-guta-load]')) {
      const sold = row.querySelector('[data-sold]');
      const returned = row.querySelector('[data-returned]');
      const amount = row.querySelector('[data-amount]');
      const priceReason = row.querySelector('[data-price-reason]');
      const hasPrice = row.dataset.savedPrice !== '';
      const suggested = cents(n(sold.value)*n(row.dataset.savedPrice));
      priceReason.required = hasPrice && sold.value !== '' && amount.value !== '' && cents(amount.value)!==suggested;
      const missing = Math.round((n(row.dataset.gutaLoad)-n(sold.value)-n(returned.value))*1000)/1000;
      const pending = sold.value === '' || returned.value === '';
      row.querySelector('[data-missing]').textContent = pending ? 'Pending' : missing < 0 ? 'Over loaded' : qfmt(missing);
      row.classList.toggle('guta-row-warning', !pending && missing !== 0);
      row.querySelector('[data-reason]').required = !pending && missing > 0;
      returned.setCustomValidity(!pending && missing < 0 ? 'Sold and returned quantities exceed the loaded quantity.' : '');
      amount.setCustomValidity(n(sold.value)>0 && cents(amount.value)===0 ? 'Enter the actual sales total.' : n(sold.value)===0 && cents(amount.value)>0 ? 'Enter the sold quantity for this sale.' : '');
      sales += cents(amount.value);
    }
    const cash = cents(form.elements.cash.value);
    const payments = cash + cents(form.elements.mobile.value) + cents(form.elements.bank.value);
    const expected = cents(data.float) + cash - cents(data.expenses);
    const counted = form.elements.counted.value;
    const difference = cents(counted) - expected;
    id('gutaSalesTotal').textContent = fmt(sales/100);
    id('gutaCashSales').textContent = fmt(cash/100);
    id('gutaExpected').textContent = fmt(expected/100);
    id('gutaPaymentCheck').textContent = payments===sales ? `Payment total: ${fmt(payments/100)} TZS · Matches product sales` : `Payment total: ${fmt(payments/100)} TZS · Must equal ${fmt(sales/100)} TZS`;
    id('gutaPaymentCheck').classList.toggle('guta-warning',payments!==sales);
    form.elements.cash.setCustomValidity(payments!==sales?'Cash, mobile and bank sales must add up to product sales.':'');
    id('gutaDifference').textContent = counted==='' ? 'Pending' : fmt(difference/100);
    id('gutaDifference').classList.toggle('guta-warning', counted!=='' && difference!==0);
    id('gutaCashStatus').textContent = counted==='' ? 'Count the cash at closing to calculate a difference.' : difference===0 ? 'Cash matches the expected amount.' : difference<0 ? 'Cash shortage. Enter a reason before closing.' : 'Cash surplus. Enter a reason before closing.';
    form.elements.variance_reason.required = counted!=='' && difference!==0;
  }
  form.addEventListener('input', event => {
    if (event.target.matches('[data-sold]')) {
      const row = event.target.closest('[data-guta-load]');
      if (row.dataset.savedPrice !== '') {
        const amount = row.querySelector('[data-amount]');
        amount.value = event.target.value === '' ? '' : String(cents(n(event.target.value)*n(row.dataset.savedPrice))/100);
      }
    }
    refresh();
  });
  form.addEventListener('submit', e => {if (!window.confirm('Close this Guta trip? This will finalize sales and return unsold goods to shop stock.')) e.preventDefault();});
  refresh();
})();
