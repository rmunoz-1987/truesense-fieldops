(function () {
  var cfg = {};
  try {
    var el = document.getElementById('qe-config');
    if (el) cfg = JSON.parse(el.textContent || '{}');
  } catch (e) {
    cfg = {};
  }
  var markup = Number(cfg.markup) || 1.25;
  var taxRate = Number(cfg.taxRate);
  if (!isFinite(taxRate) || taxRate < 0) taxRate = 0.0825;
  if (taxRate > 1) taxRate = taxRate / 100;
  var depositMin = Number(cfg.depositMin);
  if (!isFinite(depositMin)) depositMin = 1000;
  var validDays = Number(cfg.validDays) || 15;
  var showCost = !!cfg.showCost;


  var QE_GRIP_SVG = '<svg class="qe-grip-icon" viewBox="0 0 10 16" width="12" height="20" aria-hidden="true" focusable="false">' +
    '<circle cx="3" cy="3" r="1.25"/><circle cx="7" cy="3" r="1.25"/>' +
    '<circle cx="3" cy="8" r="1.25"/><circle cx="7" cy="8" r="1.25"/>' +
    '<circle cx="3" cy="13" r="1.25"/><circle cx="7" cy="13" r="1.25"/>' +
    '</svg>';
  function qeDragBtn(section) {
    var label = section ? 'Drag section' : 'Drag to reorder';
    var cls = section ? 'qe-drag qe-sec-drag' : 'qe-drag';
    return '<span class="' + cls + '" draggable="true" title="' + label + '" role="button" tabindex="0" aria-label="' + label + '">' + QE_GRIP_SVG + '</span>';
  }
  function qeMoveBtns(section) {
    if (section) {
      return '<button type="button" class="qe-up" title="Move section up" aria-label="Move section up">\u25B2</button>' +
        '<button type="button" class="qe-down" title="Move section down" aria-label="Move section down">\u25BC</button>';
    }
    return '<button type="button" class="qe-up" title="Move up" aria-label="Move up">\u25B2</button>' +
      '<button type="button" class="qe-down" title="Move down" aria-label="Move down">\u25BC</button>';
  }

  function n(v) {
    var x = parseFloat(v);
    return isFinite(x) ? x : 0;
  }
  function money(v) {
    var s = Math.abs(Number(v) || 0).toFixed(2);
    return (v < 0 ? '-' : '') + '$' + s.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  }
  function taxRound(v) {
    return Math.round((Number(v) + Number.EPSILON) * 100) / 100;
  }
  function halfUp(v) {
    var sign = v < 0 ? -1 : 1;
    var parts = Math.abs(Number(v) || 0).toFixed(8).split('.');
    var whole = parseInt(parts[0], 10);
    var frac = (parts[1] || '0') + '00000000';
    var cents = whole * 100 + parseInt(frac.slice(0, 2), 10);
    if (parseInt(frac.slice(2), 10) >= 500000) cents += 1;
    return sign * (cents / 100);
  }
  function qs(root, sel) {
    return (root || document).querySelector(sel);
  }
  function qsa(root, sel) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  }
  function form() {
    return document.getElementById('quote-form');
  }
  function linesBox() {
    return document.getElementById('quote-lines');
  }
  function val(row, name) {
    var input = qs(row, '[name="' + name + '"]');
    return input ? input.value : '';
  }
  function setVal(row, name, value) {
    var input = qs(row, '[name="' + name + '"]');
    if (input) input.value = value;
  }
  function kindOf(row) {
    return (val(row, 'line_kind') || row.getAttribute('data-kind') || 'item');
  }
  function isMonthly(row) {
    if (kindOf(row) === 'monthly') return true;
    var typ = val(row, 'line_item_type');
    if (typ === 'monthly') return true;
    var unit = (val(row, 'line_unit') || '').toLowerCase();
    if (['mo', 'month', 'months', '/mo', 'monthly'].indexOf(unit) >= 0) return true;
    var text = ((val(row, 'line_name') || '') + ' ' + (val(row, 'line_description') || '')).toLowerCase();
    return text.indexOf('billed separately') >= 0 || text.indexOf('per month') >= 0 || text.indexOf('/mo') >= 0 || text.indexOf('monthly') >= 0;
  }
  function isOptional(row) {
    return val(row, 'line_optional') === '1';
  }
  function isOptionalSection(sec) {
    if (!sec) return false;
    var group = sec.querySelector('[data-kind="group"]');
    return group && val(group, 'line_optional') === '1';
  }
  function isAfter(row) {
    var k = kindOf(row);
    if (k === 'group' || k === 'tax' || k === 'subtotal' || k === 'discount') return false;
    if (isMonthly(row)) return true;
    if (isOptional(row)) {
      var sec = row.closest && row.closest('.qe-sec');
      if (sec && isOptionalSection(sec) && sec.id !== 'qe-after' && sec.id !== 'qe-monthly') return false;
      return true;
    }
    return false;
  }
  function itemType(row) {
    var typ = val(row, 'line_item_type');
    if (typ) return typ;
    if (isMonthly(row)) return 'monthly';
    var unit = (val(row, 'line_unit') || '').toLowerCase();
    if (unit.indexOf('h/') >= 0 || ['hr', 'hrs', 'hour', 'hours', 'h'].indexOf(unit) >= 0 || /\d+(?:\.\d+)?\s*h(?:\b|\/)/.test(unit)) return 'labor';
    var name = ((val(row, 'line_name') || '') + ' ' + (val(row, 'line_description') || '')).toLowerCase();
    if (unit === 'trip' || unit === 'trips' || name.indexOf('trip charges') === 0 || name.indexOf('plan design') >= 0 || name.indexOf('permit fee') >= 0 || name.indexOf('as-built') >= 0) return 'service';
    return 'material';
  }
  function extOf(row) {
    if (kindOf(row) !== 'item' && kindOf(row) !== 'monthly' && kindOf(row) !== '') return 0;
    // A saved line amount wins, same as the server, so editor, print and list agree.
    // Editing qty or unit price clears it (clearSavedAmount) so the save sends qty x price.
    var saved = val(row, 'line_amount');
    if (String(saved).trim() !== '') return halfUp(n(saved));
    return halfUp(n(val(row, 'line_qty')) * n(val(row, 'line_sell')));
  }
  function clearSavedAmount(row) {
    if (!row) return;
    var k = kindOf(row);
    if (k !== 'item' && k !== 'monthly' && k !== '') return;
    var hidden = qs(row, '[name="line_amount"]');
    if (hidden) hidden.value = '';
  }
  function hasManualTax() {
    return qsa(linesBox(), '[data-line]').some(function (row) {
      return kindOf(row) === 'tax' && !isAfter(row);
    });
  }
  function salesTaxLabel(rate) {
    var r = Number(rate);
    if (!isFinite(r) || r <= 0) return 'Sales tax';
    if (r > 1) r = r / 100;
    var pct = r * 100;
    var text = String(parseFloat(pct.toPrecision(12)));
    return 'Sales tax (' + text + '%)';
  }
  function readTaxRateInput() {
    var inp = document.getElementById('tax_rate');
    if (!inp) return taxRate;
    var r = Number(inp.value);
    if (!isFinite(r) || r < 0) return taxRate;
    if (r > 1) r = r / 100;
    return r;
  }
  function itemTaxRows() {
    return qsa(linesBox(), '[data-line]').filter(function (row) {
      var k = kindOf(row);
      if (k !== 'item' && k !== '') return false;
      if (isAfter(row) || isMonthly(row) || isEmptyLine(row)) return false;
      return !!qs(row, '[data-taxable-box]');
    });
  }
  function syncTaxAll() {
    var box = document.getElementById('qe-tax-all');
    if (!box) return;
    var rows = itemTaxRows();
    box.checked = !!(rows.length && rows.every(function (row) {
      return val(row, 'line_taxable') === '1';
    }));
  }
  function setTaxAll(on) {
    itemTaxRows().forEach(function (row) {
      var box = qs(row, '[data-taxable-box]');
      if (box) box.checked = !!on;
      setVal(row, 'line_taxable', on ? '1' : '0');
      row.setAttribute('data-tax-locked', '1');
    });
    recalc();
  }
  function defaultTaxable(typ) {
    return typ === 'material' ? '1' : '0';
  }
  function syncExt(row) {
    var amt = extOf(row);
    var cell = qs(row, '.qe-ext');
    if (!cell) return;
    var inp = qs(cell, '.qe-ext-input');
    if (inp) {
      if (document.activeElement !== inp) inp.value = amt ? String(amt) : '';
    } else {
      cell.textContent = money(amt);
    }
  }
  function sectionRows(sec) {
    return qsa(sec, '[data-line]');
  }
  function updateSection(sec) {
    var mat = 0, lab = 0, svc = 0, taxable = 0, count = 0, tax = 0, costSum = 0;
    var taxRows = [];
    var subRows = [];
    var hours = 0;
    sectionRows(sec).forEach(function (row) {
      var k = kindOf(row);
      if (k === 'group') return;
      if (k === 'subtotal') {
        subRows.push(row);
        return;
      }
      if (k === 'tax') {
        taxRows.push(row);
        return;
      }
      if (isAfter(row)) return;
      if (k !== 'item' && k !== '') return;
      if (isEmptyLine(row)) return;
      count += 1;
      var amt = extOf(row);
      var typ = itemType(row);
      if (typ === 'labor') {
        lab += amt;
        hours += n(val(row, 'line_qty'));
      } else if (typ === 'service') svc += amt;
      else mat += amt;
      if (val(row, 'line_taxable') === '1') taxable += amt;
      costSum += n(val(row, 'line_qty')) * n(val(row, 'line_cost'));
      syncExt(row);
    });
    tax = halfUp(taxable * taxRate);
    var total = halfUp(mat + lab + svc + tax);
    if (taxRows.length) {
      setVal(taxRows[0], 'line_amount', String(tax));
      var nameInp = qs(taxRows[0], '[name="line_name"]');
      if (nameInp) nameInp.value = salesTaxLabel(taxRate);
      for (var ti = 1; ti < taxRows.length; ti++) setVal(taxRows[ti], 'line_amount', '0');
    }
    if (subRows.length) {
      setVal(subRows[0], 'line_amount', String(total));
      for (var si = 1; si < subRows.length; si++) setVal(subRows[si], 'line_amount', '0');
    }
    function set(id, v) {
      var node = qs(sec, id);
      if (node) node.textContent = v;
    }
    function setChip(sel, label, val, asMoney) {
      var node = qs(sec, sel);
      if (!node) return;
      if (!val) {
        node.hidden = true;
        node.textContent = label + ' ' + (asMoney ? money(0) : '');
        return;
      }
      node.hidden = false;
      node.textContent = label + ' ' + (asMoney ? money(val) : String(val));
    }
    set('.qe-count', String(count) + (count === 1 ? ' item' : ' items'));
    setChip('.qe-mat', 'Parts', mat, true);
    setChip('.qe-lab', 'Labor', lab, true);
    setChip('.qe-hrs', 'Hours', hours, false);
    setChip('.qe-svc', 'Services', svc, true);
    set('.qe-sec-tax', 'Tax ' + money(tax));
    set('.qe-sec-total', money(total));
    if (showCost) {
      var chip = qs(sec, '.qe-margin-chip');
      if (chip) {
        var sellAmt = mat + lab + svc;
        var marg = sellAmt - costSum;
        var pct = sellAmt ? (marg / sellAmt * 100) : 0;
        chip.hidden = false;
        var costLab = money(costSum).replace(/\.00$/, '');
        var bits = ['Cost ' + costLab, pct.toFixed(0) + '% margin'];
        if (costSum > 0) bits.push((sellAmt / costSum).toFixed(2) + 'x');
        chip.textContent = bits.join(' · ');
      }
    }
    return { mat: mat, lab: lab, svc: svc, tax: tax, total: total, taxable: taxable, count: count };
  }
  function readMilestones() {
    var rows = qsa(document, '[data-mile]');
    var out = [];
    rows.forEach(function (row) {
      var nameEl = qs(row, '[name="ms_name"]');
      var modeEl = qs(row, '[name="ms_mode"]');
      var valEl = qs(row, '[name="ms_value"]');
      var name = ((nameEl && nameEl.value) || '').trim() || 'Payment';
      var mode = (modeEl && modeEl.value) === 'amount' ? 'amount' : 'percent';
      out.push({ name: name, mode: mode, value: n(valEl && valEl.value) });
    });
    if (!out.length) out = [{ name: 'Deposit', mode: 'percent', value: 50 }, { name: 'Completion', mode: 'percent', value: 50 }];
    return out;
  }
  function scheduleAmounts(total) {
    var miles = readMilestones();
    var out = [];
    var assigned = 0;
    for (var i = 0; i < miles.length; i++) {
      var amt;
      if (i === miles.length - 1) amt = halfUp(total - assigned);
      else if (miles[i].mode === 'amount') amt = halfUp(miles[i].value);
      else amt = halfUp(total * (Number(miles[i].value) || 0) / 100);
      out.push({ name: miles[i].name, mode: miles[i].mode, value: miles[i].value, amount: amt });
      assigned = halfUp(assigned + amt);
    }
    return out;
  }
  function depositHeading() {
    var miles = readMilestones();
    var first = miles[0] || { name: 'Deposit', mode: 'percent', value: 50 };
    if ((first.mode || 'percent') === 'percent' && first.value != null && first.value !== '') {
      return first.name + ' (' + String(first.value) + '%)';
    }
    return first.name || 'Deposit';
  }
  function milestoneRowHtml(opts) {
    opts = opts || {};
    var name = (opts.name || 'Payment').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
    var mode = opts.mode === 'amount' ? 'amount' : 'percent';
    var val = opts.value == null ? '' : String(opts.value);
    var amt = opts.amount == null ? '' : money(opts.amount);
    return '<div class="qe-mile" data-mile>' +
      '<input name="ms_name" value="' + name + '" placeholder="Name" maxlength="80">' +
      '<select name="ms_mode"><option value="percent"' + (mode !== 'amount' ? ' selected' : '') + '>Percent</option>' +
      '<option value="amount"' + (mode === 'amount' ? ' selected' : '') + '>Dollars</option></select>' +
      '<input name="ms_value" type="number" step="0.01" min="0" value="' + val + '">' +
      '<span class="qe-mile-amt muted" data-ms-amt>' + amt + '</span>' +
      '<button type="button" class="plat-btn plat-btn-ghost" onclick="foRemoveMilestone(this)">Remove</button></div>';
  }
  window.foAddMilestone = function () {
    var box = document.getElementById('qe-mile-rows');
    if (!box) return;
    box.insertAdjacentHTML('beforeend', milestoneRowHtml({ name: 'Payment', mode: 'percent', value: 0 }));
    recalc();
  };
  window.foRemoveMilestone = function (btn) {
    var row = btn && btn.closest ? btn.closest('[data-mile]') : null;
    var box = document.getElementById('qe-mile-rows');
    if (!row || !box) return;
    if (qsa(box, '[data-mile]').length <= 1) return;
    row.parentNode.removeChild(row);
    recalc();
  };
  var GROUP_ORDER = ['material', 'labor', 'service'];
  var GROUP_LABELS = { material: 'Parts', labor: 'Labor', service: 'Services' };
  function groupType(row) {
    if (!row) return 'material';
    if (isMonthly(row) || kindOf(row) === 'monthly') return 'monthly';
    var t = itemType(row);
    if (t === 'labor' || t === 'service') return t;
    return 'material';
  }
  function syncLaborRow(row) {
    var typ = groupType(row);
    if (typ === 'monthly') {
      row.setAttribute('data-type', 'monthly');
      return;
    }
    row.setAttribute('data-type', typ);
    if (!showCost) return;
    var cell = qs(row, 'td.qe-cost');
    if (!cell) return;
    var visible = qs(cell, 'input[name="line_cost"]:not([type="hidden"])');
    var hidden = qs(cell, 'input[name="line_cost"][type="hidden"]');
    var stored = visible ? visible.value : (hidden ? hidden.value : '');
    var hasCost = stored && Number(stored) !== 0;
    if (typ === 'labor' && !hasCost) {
      if (visible) {
        visible.setAttribute('type', 'hidden');
        visible.value = '';
      }
      cell.classList.add('qe-cost-hidden');
    } else {
      cell.classList.remove('qe-cost-hidden');
      var inp = visible || hidden;
      if (inp && inp.getAttribute('type') === 'hidden' && typ !== 'labor') {
        inp.setAttribute('type', 'number');
        inp.setAttribute('step', '0.01');
        inp.setAttribute('min', '0');
      } else if (inp && typ === 'labor' && hasCost && inp.getAttribute('type') === 'hidden') {
        inp.setAttribute('type', 'number');
        inp.setAttribute('step', '0.01');
        inp.setAttribute('min', '0');
        inp.setAttribute('aria-label', 'Labor cost rate');
      }
    }
  }
  function ensureGroupHead(tbody, typ) {
    var head = qs(tbody, 'tr.qe-group-head[data-group="' + typ + '"]');
    if (!head) {
      head = document.createElement('tr');
      head.className = 'qe-group-head';
      head.setAttribute('data-group', typ);
      head.innerHTML = '<td class="qe-group-label">' + GROUP_LABELS[typ] + '</td>';
    }
    return head;
  }
  function arrangeSectionGroups(sec) {
    if (!sec || sec.id === 'qe-monthly') return;
    var tbody = qs(sec, 'tbody');
    if (!tbody) return;
    var quick = qs(tbody, 'tr.qe-quick-add');
    var rows = qsa(tbody, 'tr.qe-line[data-line]:not(.qe-quick-add)');
    var buckets = { material: [], labor: [], service: [] };
    rows.forEach(function (row) {
      var g = groupType(row);
      if (g === 'monthly') {
        var mon = qs(linesBox(), '#qe-monthly tbody');
        if (mon) {
          var q = qs(mon, 'tr.qe-quick-add');
          mon.insertBefore(row, q || null);
          applySectionMembership(row, mon.closest('.qe-sec'));
        }
        return;
      }
      syncLaborRow(row);
      buckets[g].push(row);
    });
    var desired = [];
    GROUP_ORDER.forEach(function (typ) {
      var head = ensureGroupHead(tbody, typ);
      if (!buckets[typ].length) {
        head.hidden = true;
        desired.push(head);
        return;
      }
      head.hidden = false;
      desired.push(head);
      buckets[typ].forEach(function (row) { desired.push(row); });
    });
    if (quick) desired.push(quick);
    // Only move a node when it is out of order. insertBefore on the focused
    // row mid-keystroke steals caret/focus in Chromium (Windows Chrome/Edge).
    var next = quick ? quick.nextSibling : null;
    for (var i = desired.length - 1; i >= 0; i--) {
      var el = desired[i];
      if (el.parentNode !== tbody || el.nextSibling !== next) {
        tbody.insertBefore(el, next);
      }
      next = el;
    }
  }
  function renumberLines() {
    var box = linesBox();
    if (!box) return;
    var si = 0;
    qsa(box, '.qe-sec').forEach(function (sec) {
      var rows = qsa(sec, 'tr.qe-line[data-line]:not(.qe-quick-add)');
      var skipEmptySpecial = (sec.id === 'qe-after' || sec.id === 'qe-monthly') && !rows.length;
      if (skipEmptySpecial) {
        qsa(sec, '.qe-line-no').forEach(function (el) { el.textContent = ''; });
        return;
      }
      si += 1;
      rows.forEach(function (row, i) {
        var el = qs(row, '.qe-line-no');
        if (el) el.textContent = si + '.' + (i + 1);
      });
    });
  }
  function recalc(opts) {
    var box = linesBox();
    if (!box) return;
    // Skip grouping while a typable field is mid-keystroke: insertBefore on the
    // focused row steals the caret in Chromium (Windows Chrome/Edge).
    if (!opts || opts.arrange !== false) {
      qsa(box, '.qe-sec').forEach(function (sec) {
        if (sec.id !== 'qe-monthly') arrangeSectionGroups(sec);
      });
    }
    renumberLines();
    var subtotal = 0, tax = 0, cost = 0, sell = 0;
    qsa(box, '.qe-sec').forEach(function (sec) {
      if (sec.id === 'qe-after' || sec.id === 'qe-monthly') return;
      var s = updateSection(sec);
      if (isOptionalSection(sec)) return;
      subtotal += s.mat + s.lab + s.svc;
      tax += s.tax;
    });
    // After-total and ungrouped rows (options / monthly / leftover)
    qsa(box, '[data-line]').forEach(function (row) {
      if (row.closest && row.closest('.qe-sec') && !isAfter(row) && kindOf(row) !== 'tax') {
        // already in section breakdown, still add cost/sell
      }
      var k = kindOf(row);
      var qty = n(val(row, 'line_qty'));
      if (k === 'item' || k === 'monthly' || k === '') {
        cost += qty * n(val(row, 'line_cost'));
        if (!isAfter(row)) sell += extOf(row);
        if (isAfter(row)) syncExt(row);
      }
    });
    sell = halfUp(sell);
    tax = halfUp(tax);
    var total = halfUp(sell + tax);
    var sched = scheduleAmounts(total);
    var deposit = (total >= depositMin && total > 0 && sched.length) ? sched[0].amount : 0;
    var margin = sell - cost;
    var mp = sell ? (margin / sell * 100) : 0;
    var up = cost ? (margin / cost * 100) : 0;
    function el(id, tx) {
      var node = document.getElementById(id);
      if (node) node.textContent = tx;
    }
    el('qe-subtotal', money(sell));
    el('qe-tax', money(tax));
    el('qe-total', money(total));
    el('qe-deposit', deposit ? (depositHeading() + ': ' + money(deposit)) : 'No deposit on this total');
    qsa(document, '[data-ms-amt]').forEach(function (cell, i) {
      if (i < sched.length) cell.textContent = money(sched[i].amount);
    });
    el('qm-cost', money(cost));
    el('qm-sell', money(sell));
    el('qm-margin', money(margin));
    el('qm-mpct', mp.toFixed(1));
    el('qm-upct', up.toFixed(1));
    syncTaxAll();
    syncSecSticky();
  }

  function esc(s) {
    return String(s || '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
  }
  function extraInputs(opts) {
    opts = opts || {};
    function hv(name, val) {
      return '<input type="hidden" name="' + name + '" value="' + esc(val || '') + '">';
    }
    return hv('line_package_group', opts.package_group)
      + hv('line_package_tier', opts.package_tier)
      + hv('line_package_recommended', opts.package_recommended ? '1' : '0')
      + hv('line_hide_qty', opts.hide_qty ? '1' : '0')
      + hv('line_hide_price', opts.hide_price ? '1' : '0')
      + hv('line_hide_lines', opts.hide_lines ? '1' : '0')
      + hv('line_section_total_only', opts.section_total_only ? '1' : '0')
      + hv('line_bundle_parent', opts.bundle_parent || '');
  }
  function rowHtml(opts) {
    opts = opts || {};
    var kind = opts.kind || 'item';
    var typ = opts.item_type || (kind === 'group' ? '' : 'material');
    var taxable = opts.taxable == null ? (typ === 'material' ? '1' : '0') : (opts.taxable ? '1' : '0');
    var optional = opts.optional ? '1' : '0';
    var qty = opts.qty == null || opts.qty === '' ? (kind === 'item' ? '1' : '') : String(opts.qty);
    var cost = (opts.cost == null || opts.cost === '' || Number(opts.cost) === 0) ? '' : String(opts.cost);
    var sell = opts.sell == null || opts.sell === '' ? '' : String(opts.sell);
    var name = esc(opts.name);
    var desc = esc(opts.description).replace(/&quot;/g, '"'); // textarea
    desc = (opts.description || '').replace(/&/g, '&amp;').replace(/</g, '&lt;');
    var unit = esc(opts.unit);
    var cid = opts.catalog_id || '';
    var amt = opts.amount == null || opts.amount === '' ? '' : String(opts.amount);
    var hours = opts.hours == null || opts.hours === '' ? '' : String(opts.hours);
    var area = esc(opts.area);
    if (kind === 'group') {
      return '<input type="hidden" name="line_description" value="">' +
        '<input type="hidden" name="line_qty" value="0">' +
        '<input type="hidden" name="line_cost" value="">' +
        '<input type="hidden" name="line_sell" value="">' +
        '<input type="hidden" name="line_catalog_id" value="">' +
        '<input type="hidden" name="line_unit" value="">' +
        '<input type="hidden" name="line_kind" value="group">' +
        '<input type="hidden" name="line_amount" value="">' +
        '<input type="hidden" name="line_taxable" value="0">' +
        '<input type="hidden" name="line_optional" value="' + optional + '">' +
        '<input type="hidden" name="line_item_type" value="">' +
        '<input type="hidden" name="line_hours" value="">' +
        '<input type="hidden" name="line_area" value="">' +
        '<input type="hidden" name="line_bundle_parent" value="">';
    }
    if (kind === 'tax' || kind === 'subtotal' || kind === 'text' || kind === 'discount') {
      return '<div class="qe-hidden" data-line data-kind="' + kind + '">' +
        '<input type="hidden" name="line_name" value="' + name + '">' +
        '<input type="hidden" name="line_description" value="' + desc.replace(/"/g, '&quot;') + '">' +
        '<input type="hidden" name="line_qty" value="' + qty + '">' +
        '<input type="hidden" name="line_cost" value="' + cost + '">' +
        '<input type="hidden" name="line_sell" value="' + sell + '">' +
        '<input type="hidden" name="line_catalog_id" value="' + cid + '">' +
        '<input type="hidden" name="line_unit" value="' + unit + '">' +
        '<input type="hidden" name="line_kind" value="' + kind + '">' +
        '<input type="hidden" name="line_amount" value="' + amt + '">' +
        '<input type="hidden" name="line_taxable" value="0">' +
        '<input type="hidden" name="line_optional" value="0">' +
        '<input type="hidden" name="line_item_type" value="">' +
        '<input type="hidden" name="line_hours" value="">' +
        '<input type="hidden" name="line_scope" value="">' +
        extraInputs(opts) +
        '<input type="hidden" name="line_area" value="">' +
        '</div>';
    }
    var costManual;
    if (opts && opts.cost_manual === false) costManual = '0';
    else if (opts && (opts.cost_manual === true || opts.cost_manual === '1')) costManual = '1';
    else if (cost !== '' && cost != null && Number(cost) !== 0) costManual = '1';
    else costManual = '0';
    var laborBlankCost = typ === 'labor' && !cost;
    var costCell = (typ === 'labor' && showCost && laborBlankCost)
      ? '<td class="qe-cost qe-cost-hidden"><input type="hidden" name="line_cost" value=""></td>'
      : (showCost
        ? '<td class="qe-cost"><input name="line_cost" type="number" step="0.01" min="0" value="' + cost + '" data-manual="' + costManual + '"' + (typ === 'labor' ? ' aria-label="Labor cost rate"' : '') + '></td>'
        : '<input type="hidden" name="line_cost" value="' + cost + '" data-manual="' + costManual + '">');
    var typeSel = typ === 'monthly'
      ? '<input type="hidden" name="line_item_type" value="monthly">'
      : ('<select name="line_item_type" class="qe-type-sel" aria-label="Line type">' +
          opt('material', typ, 'Part') + opt('labor', typ, 'Labor') + opt('service', typ, 'Service') +
          '</select>');
    var sellManual = (opts && opts.sell_manual) ? '1'
      : ((opts && opts.autofill) ? '0'
        : ((sell === '' || sell == null) ? '0' : '1'));
    var extAmt = halfUp(n(qty) * n(sell));
    var extCell = (typ === 'monthly')
      ? '<td class="qe-ext"><input class="qe-ext-input" type="number" step="0.01" min="0" value="' + (extAmt ? extAmt.toFixed(2) : '') + '" aria-label="Line total"></td>'
      : '<td class="qe-ext">' + money(extAmt) + '</td>';
    return '<td class="qe-grip">' + qeDragBtn() + qeMoveBtns() + '</td>' +
      '<td class="qe-num"><span class="qe-line-no"></span></td>' +
      '<td class="qe-qty"><input name="line_qty" type="number" step="any" min="0" value="' + qty + '"></td>' +
      '<td class="qe-desc">' + typeSel + '<textarea name="line_name" rows="1" class="qe-desc-input" placeholder="Description">' + name + '</textarea></td>' +
      costCell +
      '<td class="qe-price"><input name="line_sell" type="number" step="any" min="0" value="' + sell + '" data-manual="' + sellManual + '"' + (typ === 'monthly' ? ' placeholder="Rate"' : '') + '></td>' +
      extCell +
      '<td class="qe-row-actions">' +
      '<button type="button" class="qe-toggle" aria-label="Details" title="Details" aria-expanded="false">Details</button>' +
      '<button type="button" class="qe-dup-row" aria-label="Duplicate this row" title="Duplicate">Duplicate</button>' +
      '<button type="button" class="qe-del-row" aria-label="Remove this row" title="Remove">Remove</button>' +
      '<input type="hidden" name="line_catalog_id" value="' + cid + '">' +
      '<input type="hidden" name="line_kind" value="' + (kind === 'monthly' ? 'item' : kind) + '">' +
      '<input type="hidden" name="line_amount" value="' + amt + '">' +
      '<input type="hidden" name="line_scope" value="">' +
      extraInputs(opts) +
      '</td>' +
      '<td class="qe-expand" hidden>' +
      '<label>Notes <textarea name="line_description" rows="2" placeholder="Notes">' + desc + '</textarea></label>' +
      '<label>Unit <input name="line_unit" value="' + unit + '" placeholder="ea"></label>' +
      '<label>Hours <input name="line_hours" type="number" step="any" min="0" value="' + hours + '"></label>' +
      '<label class="qe-check"><input type="checkbox" data-taxable-box value="1"' + (taxable === '1' ? ' checked' : '') + '> Tax' +
      '<input type="hidden" name="line_taxable" value="' + taxable + '"></label>' +
      '<label class="qe-check"><input type="checkbox" data-optional-box value="1"' + (optional === '1' ? ' checked' : '') + '> Optional' +
      '<input type="hidden" name="line_optional" value="' + optional + '"></label>' +
      '<label>Area <input name="line_area" value="' + area + '" placeholder="Area or room"></label>' +
      '<label class="qe-check"><input type="checkbox" data-monthly-box value="1"' + (typ === 'monthly' ? ' checked' : '') + '> Monthly</label>' +
      '</td>';
  }
  function opt(value, current, label) {
    return '<option value="' + value + '"' + (current === value ? ' selected' : '') + '>' + label + '</option>';
  }
  function makeItemRow(opts) {
    var tr = document.createElement('tr');
    tr.className = 'qe-line';
    tr.setAttribute('data-line', '');
    tr.setAttribute('data-kind', opts && opts.kind === 'monthly' ? 'item' : (opts && opts.kind) || 'item');
    var typ = (opts && opts.item_type) || ((opts && opts.kind) === 'monthly' ? 'monthly' : 'material');
    if (typ !== 'monthly' && typ !== 'labor' && typ !== 'service') typ = 'material';
    tr.setAttribute('data-type', typ);
    tr.innerHTML = rowHtml(opts);
    return tr;
  }
  function sectionTools(opts) {
    opts = opts || {};
    var pkg = esc(opts.package_group);
    var tier = opts.package_tier || '';
    return '<details class="qe-sec-opts" onclick="event.stopPropagation()"><summary class="qe-sec-opts-toggle">Section options</summary><div class="qe-sec-tools">' +
      '<label>Package <input data-pkg-group-box value="' + pkg + '" placeholder="Name to group Good / Better / Best"></label>' +
      '<label>Tier <select data-pkg-tier-box>' +
      opt('', tier, 'None') + opt('good', tier, 'Good') + opt('better', tier, 'Better') + opt('best', tier, 'Best') +
      '</select></label>' +
      '<label class="qe-check"><input type="checkbox" data-pkg-rec-box value="1"' + (opts.package_recommended ? ' checked' : '') + '> Recommended</label>' +
      '<label class="qe-check"><input type="checkbox" data-hide-qty-box value="1"' + (opts.hide_qty ? ' checked' : '') + '> Hide qty</label>' +
      '<label class="qe-check"><input type="checkbox" data-hide-price-box value="1"' + (opts.hide_price ? ' checked' : '') + '> Hide unit price</label>' +
      '<label class="qe-check"><input type="checkbox" data-total-only-box value="1"' + (opts.section_total_only || opts.hide_lines ? ' checked' : '') + '> Show section total only</label>' +
      '</div></details>';
  }
  function makeSection(name, rows, hiddenExtras, optional, opts) {
    opts = opts || {};
    var sec = document.createElement('details');
    sec.className = 'qe-sec' + (optional ? ' qe-sec-optional' : '');
    sec.open = true;
    var sum = document.createElement('summary');
    sum.className = 'qe-sec-head';
    var optBox = optional
      ? '<label class="qe-sec-opt" onclick="event.stopPropagation()">' +
        '<input type="checkbox" data-section-optional value="1" checked> Optional</label>'
      : '';
    var groupOpts = {
      kind: 'group', name: name, optional: !!optional,
      package_group: opts.package_group, package_tier: opts.package_tier,
      package_recommended: opts.package_recommended,
      hide_qty: opts.hide_qty, hide_price: opts.hide_price,
      hide_lines: opts.hide_lines, section_total_only: opts.section_total_only
    };
    sum.innerHTML = '<button type="button" class="qe-sec-fold" aria-expanded="true" title="Expand or collapse section" aria-label="Expand or collapse section"></button>' +
      qeDragBtn(true) +
      '<div class="qe-sec-title">' +
      '<span data-line data-kind="group">' + rowHtml(groupOpts) +
      '<input name="line_name" value="' + esc(name) + '" placeholder="Section name">' +
      '<input type="hidden" name="line_package_group" value="' + esc(opts.package_group) + '" data-pkg-group>' +
      '<input type="hidden" name="line_package_tier" value="' + esc(opts.package_tier) + '" data-pkg-tier>' +
      '<input type="hidden" name="line_package_recommended" value="' + (opts.package_recommended ? '1' : '0') + '" data-pkg-rec>' +
      '<input type="hidden" name="line_hide_qty" value="' + (opts.hide_qty ? '1' : '0') + '" data-hide-qty>' +
      '<input type="hidden" name="line_hide_price" value="' + (opts.hide_price ? '1' : '0') + '" data-hide-price>' +
      '<input type="hidden" name="line_hide_lines" value="' + (opts.hide_lines ? '1' : '0') + '" data-hide-lines>' +
      '<input type="hidden" name="line_section_total_only" value="' + (opts.section_total_only ? '1' : '0') + '" data-total-only>' +
      '</span></div>' +
      '<div class="qe-sec-meta">' +
      '<span class="qe-count">0 items</span>' +
      '<span class="qe-mat" hidden>Parts $0.00</span>' +
      '<span class="qe-lab" hidden>Labor $0.00</span>' +
      '<span class="qe-hrs" hidden></span>' +
      '<span class="qe-svc" hidden>Services $0.00</span>' +
      '<span class="qe-sec-tax">Tax $0.00</span>' +
      '<b class="qe-sec-total">$0.00</b>' +
      (showCost ? '<span class="qe-margin-chip" hidden></span>' : '') +
      '<span class="qe-sec-actions">' +
      qeMoveBtns(true) +
      optBox +
      '<button type="button" class="plat-btn plat-btn-ghost qe-dup-sec">Duplicate</button>' +
      '<button type="button" class="plat-btn plat-btn-ghost qe-del-sec">Remove section</button>' +
      '</span></div>';
    var body = document.createElement('div');
    body.className = 'qe-sec-body';
    body.innerHTML = '<textarea name="line_scope" class="qe-scope" rows="1" placeholder="Short scope for the client"></textarea>' +
      sectionTools(opts);
    var table = document.createElement('table');
    table.className = 'qe-table';
    table.innerHTML = tableHead();
    var tb = table.querySelector('tbody');
    (rows || []).forEach(function (row) { tb.appendChild(row); });
    body.appendChild(table);
    var add = document.createElement('button');
    add.type = 'button';
    add.className = 'qe-add-line';
    add.textContent = '+ Add line';
    body.appendChild(add);
    if (hiddenExtras) {
      var wrap = document.createElement('div');
      wrap.className = 'qe-hidden-lines';
      wrap.innerHTML = hiddenExtras;
      body.appendChild(wrap);
    }
    sec.appendChild(sum);
    sec.appendChild(body);
    return sec;
  }
  function tableHead(priceLabel) {
    return '<thead><tr>' +
      '<th class="qe-grip"></th>' +
      '<th class="qe-num">#</th>' +
      '<th class="qe-qty" data-col="qty">Qty<span class="qe-col-resizer" data-col="qty"></span></th>' +
      '<th class="qe-desc" data-col="desc">Description<span class="qe-col-resizer" data-col="desc"></span></th>' +
      (showCost ? '<th class="qe-cost" data-col="cost">Cost<span class="qe-col-resizer" data-col="cost"></span></th>' : '') +
      '<th class="qe-price" data-col="price">' + (priceLabel || 'Unit price') + '<span class="qe-col-resizer" data-col="price"></span></th>' +
      '<th class="qe-ext" data-col="ext">Total<span class="qe-col-resizer" data-col="ext"></span></th>' +
      '<th class="qe-row-actions">Actions</th>' +
      '</tr></thead><tbody></tbody>';
  }
  function afterSection() {
    var box = linesBox();
    var after = qs(box, '#qe-after');
    if (after) return after;
    after = document.createElement('details');
    after.className = 'qe-sec';
    after.id = 'qe-after';
    after.open = true;
    after.innerHTML = '<summary class="qe-sec-head"><button type="button" class="qe-sec-fold" title="Expand or collapse section" aria-label="Expand or collapse section"></button><span class="qe-sec-slot" aria-hidden="true"></span><div class="qe-sec-title"><b>Options</b></div>' +
      '<div class="qe-sec-meta"><span class="muted">Not included in the total unless the client ticks them</span></div></summary>' +
      '<div class="qe-sec-body"><table class="qe-table">' + tableHead() + '</table><button type="button" class="qe-add-line">+ Add line</button></div>';
    var monthly = qs(box, '#qe-monthly');
    if (monthly) box.insertBefore(after, monthly);
    else box.appendChild(after);
    return after;
  }
  function monthlySection() {
    var box = linesBox();
    var monthly = qs(box, '#qe-monthly');
    if (monthly) return monthly;
    monthly = document.createElement('details');
    monthly.className = 'qe-sec';
    monthly.id = 'qe-monthly';
    monthly.open = true;
    monthly.innerHTML = '<summary class="qe-sec-head"><button type="button" class="qe-sec-fold" title="Expand or collapse section" aria-label="Expand or collapse section"></button><span class="qe-sec-slot" aria-hidden="true"></span><div class="qe-sec-title"><b>Monthly</b></div>' +
      '<div class="qe-sec-meta"><span class="muted">Billed separately. Not included in the job total or deposit</span></div></summary>' +
      '<div class="qe-sec-body"><table class="qe-table">' + tableHead('Rate / mo') + '</table><button type="button" class="qe-add-line">+ Add line</button></div>';
    box.appendChild(monthly);
    return monthly;
  }
  function targetBody(optional, monthly) {
    if (monthly) {
      return qs(monthlySection(), 'tbody');
    }
    if (optional) {
      return qs(afterSection(), 'tbody');
    }
    var box = linesBox();
    var secs = qsa(box, '.qe-sec:not(#qe-after):not(#qe-monthly)');
    var sec = secs[secs.length - 1];
    if (!sec) {
      sec = makeSection('Section');
      box.insertBefore(sec, qs(box, '#qe-after'));
    }
    sec.open = true;
    return qs(sec, 'tbody');
  }
  function addItem(opts) {
    var typ = (opts && opts.item_type) || 'material';
    var monthly = typ === 'monthly' || (opts && (opts.kind === 'monthly' || isMonthly({ getAttribute: function () { return 'item'; }, querySelector: function () { return { value: (opts && (opts.unit || '')) }; } })));
    monthly = typ === 'monthly' || !!(opts && opts.monthly) || !!(opts && opts.kind === 'monthly');
    var row = makeItemRow(opts || { item_type: typ, taxable: typ === 'material' });
    targetBody(!!(opts && opts.optional), monthly).appendChild(row);
    recalc();
    return row;
  }
  window.foAddBlank = function () {
    addItem({ name: '', qty: 1, item_type: 'material', taxable: true, autofill: true });
  };
  window.foAddSection = function () {
    var box = linesBox();
    var sec = makeSection('New section');
    box.insertBefore(sec, qs(box, '#qe-after'));
    sec.open = true;
    recalc();
  };
  window.foAddOptionalSection = function () {
    var box = linesBox();
    var sec = makeSection('Optional section', [], '', true);
    box.insertBefore(sec, qs(box, '#qe-after'));
    sec.open = true;
    recalc();
  };
  window.foAddMonthly = function () {
    addItem({ name: '', qty: 1, item_type: 'monthly', kind: 'item', taxable: false, monthly: true, unit: 'mo' });
  };
  function parseBundle(raw) {
    if (!raw) return [];
    try { var data = JSON.parse(raw); return Array.isArray(data) ? data : []; }
    catch (e) { return []; }
  }
  function addCatalogPick(opts, bundleRaw, qty) {
    qty = qty == null ? 1 : n(qty);
    if (qty <= 0) qty = 1;
    var parent = addItem({
      name: opts.name || '',
      qty: qty,
      cost: opts.cost || '',
      sell: opts.sell || '',
      unit: opts.unit || '',
      catalog_id: opts.catalog_id || '',
      item_type: opts.item_type || 'material',
      taxable: opts.taxable == null ? true : !!opts.taxable
    });
    parseBundle(bundleRaw).forEach(function (part) {
      if (!part || !part.name) return;
      var typ = part.item_type || 'material';
      addItem({
        name: part.name,
        qty: qty * (n(part.qty_ratio) || n(part.qty) || 1),
        cost: part.cost || '',
        sell: part.sell || '',
        unit: part.unit || '',
        catalog_id: part.catalog_id || '',
        item_type: typ,
        taxable: typ === 'material',
        monthly: typ === 'monthly',
        bundle_parent: opts.catalog_id || ''
      });
    });
    return parent;
  }
  window.foAddCat = function () {
    var s = document.getElementById('cat-pick');
    if (!s || !s.value) return;
    var o = s.options[s.selectedIndex];
    var name = o.textContent.split(' · ')[0];
    addCatalogPick({
      name: name,
      cost: o.dataset.cost || '',
      sell: o.dataset.sell || '',
      unit: o.dataset.unit || '',
      catalog_id: s.value
    }, o.getAttribute('data-bundle'));
    s.value = '';
  };
  window.foAddFav = function (btn) {
    addCatalogPick({
      name: btn.getAttribute('data-name') || '',
      cost: btn.getAttribute('data-cost') || '',
      sell: btn.getAttribute('data-sell') || '',
      unit: btn.getAttribute('data-unit') || '',
      catalog_id: btn.getAttribute('data-id') || ''
    }, btn.getAttribute('data-bundle'));
  };
  window.foStarPicked = function () {
    var s = document.getElementById('cat-pick');
    if (!s || !s.value) { alert('Pick an item first'); return; }
    fetch('/api/favorites', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind: 'catalog', item_key: String(s.value), on: true }) })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (res) { if (!res.ok) { alert((res.d && res.d.error) || 'Could not save favorite'); return; } location.reload(); })
      .catch(function () { alert('Could not save favorite'); });
  };
  window.foUnstarCat = function (btn) {
    var id = btn.getAttribute('data-key');
    fetch('/api/favorites', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ kind: 'catalog', item_key: String(id), on: false }) })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (res) { if (!res.ok) { alert((res.d && res.d.error) || 'Could not save favorite'); return; } var wrap = btn.closest('.fav-chip-wrap'); if (wrap) wrap.remove(); })
      .catch(function () { alert('Could not save favorite'); });
  };
  function parseCsvText(text) {
    text = (text || '').replace(/^\ufeff/, '').trim();
    if (!text) return [];
    var lines = text.split(/\r?\n/);
    var delim = (lines[0].indexOf('\t') >= 0 && lines[0].split('\t').length >= lines[0].split(',').length) ? '\t' : ',';
    function split(line) {
      var out = [], cur = '', q = false;
      for (var i = 0; i < line.length; i++) {
        var ch = line[i];
        if (ch === '"') {
          if (q && line[i + 1] === '"') { cur += '"'; i++; }
          else q = !q;
        } else if (ch === delim && !q) { out.push(cur); cur = ''; }
        else cur += ch;
      }
      out.push(cur);
      return out;
    }
    var rows = lines.map(split).filter(function (r) { return r.some(function (c) { return String(c || '').trim(); }); });
    if (!rows.length) return [];
    var head = rows[0].map(function (c) { return String(c || '').trim().toLowerCase().replace(/ /g, '_'); });
    var known = { qty: 1, quantity: 1, desc: 1, description: 1, name: 1, item: 1, unit: 1, uom: 1, sell: 1, price: 1, rate: 1, unit_price: 1, sell_price: 1, taxable: 1, tax: 1, section: 1, package: 1, group: 1, cost: 1, type: 1, item_type: 1, category: 1, optional: 1, option: 1 };
    var hasHeader = head.some(function (h) { return known[h]; });
    var start = 0;
    var idx = {};
    if (hasHeader) {
      head.forEach(function (h, i) { if (idx[h] == null) idx[h] = i; });
      start = 1;
    }
    function cell(row, keys, fallback) {
      for (var i = 0; i < keys.length; i++) {
        var j = hasHeader ? idx[keys[i]] : fallback[i];
        if (j != null && row[j] != null && String(row[j]).trim() !== '') return String(row[j]).trim();
      }
      return '';
    }
    var out = [];
    for (var r = start; r < rows.length; r++) {
      var row = rows[r];
      var name = cell(row, ['name', 'item'], [null]);
      var desc = cell(row, ['desc', 'description'], [1]);
      var qty = cell(row, ['qty', 'quantity'], [0]);
      var unit = cell(row, ['unit', 'uom'], [2]);
      var sell = cell(row, ['sell', 'price', 'rate', 'unit_price', 'sell_price'], [3]);
      var taxable = cell(row, ['taxable', 'tax'], [4]);
      var section = cell(row, ['section', 'package', 'group'], [5]);
      var cost = cell(row, ['cost'], [6]);
      var typ = (cell(row, ['item_type', 'type', 'category'], [null]) || '').toLowerCase();
      var optional = cell(row, ['optional', 'option'], [null]);
      if (!name && !desc) continue;
      typ = typ.replace('materials', 'material').replace('labour', 'labor').replace('services', 'service');
      if (typ !== 'material' && typ !== 'labor' && typ !== 'service' && typ !== 'monthly') typ = '';
      var taxOn;
      var tl = taxable.toLowerCase();
      if (['1', 'y', 'yes', 'true', 'on', 't'].indexOf(tl) >= 0) taxOn = true;
      else if (['0', 'n', 'no', 'false', 'off', 'f'].indexOf(tl) >= 0) taxOn = false;
      else taxOn = (typ || 'material') === 'material';
      var sellN = sell === '' ? 0 : n(sell);
      var costN = cost === '' ? '' : n(cost);
      if (sell === '' && costN !== '') sellN = Math.round(costN * markup * 100) / 100;
      out.push({
        name: name || desc,
        description: desc,
        qty: qty === '' ? 1 : n(qty),
        unit: unit,
        sell: sellN,
        cost: costN,
        taxable: taxOn,
        optional: ['1', 'y', 'yes', 'true', 'on', 't', 'optional', 'option'].indexOf(optional.toLowerCase()) >= 0,
        item_type: typ || (taxOn ? 'material' : 'labor'),
        section: section
      });
    }
    return out;
  }
  window.foImportLines = function () {
    var area = document.getElementById('qe-import-text');
    var items = parseCsvText(area ? area.value : '');
    if (!items.length) { alert('Paste a header row plus lines (qty, desc, unit, sell, taxable, section).'); return; }
    var lastSec = '';
    items.forEach(function (it) {
      if (it.section && it.section !== lastSec) {
        var box = linesBox();
        var sec = makeSection(it.section);
        box.insertBefore(sec, qs(box, '#qe-after'));
        lastSec = it.section;
      }
      addItem(it);
    });
    if (area) area.value = '';
    var wrap = document.getElementById('qe-import');
    if (wrap) wrap.hidden = true;
    var menu = document.getElementById('qe-add-menu');
    if (menu) menu.hidden = true;
    recalc();
  };
  function addDays(iso, days) {
    if (!iso) return '';
    var p = iso.split('-');
    if (p.length !== 3) return '';
    var d = new Date(Date.UTC(Number(p[0]), Number(p[1]) - 1, Number(p[2])));
    if (isNaN(d.getTime())) return '';
    d.setUTCDate(d.getUTCDate() + days);
    return d.toISOString().slice(0, 10);
  }
  function syncValidUntil() {
    var manual = document.getElementById('valid_until_manual');
    if (manual && manual.value === '1') return;
    var qd = document.getElementById('quote_date');
    var vu = document.getElementById('valid_until');
    if (qd && vu) vu.value = addDays(qd.value, validDays);
  }
  function cloneSection(sec) {
    var copy = sec.cloneNode(true);
    copy.open = true;
    copy.removeAttribute('id');
    sec.parentNode.insertBefore(copy, sec.nextSibling);
    growFields(copy);
    recalc();
    return copy;
  }
  function moveEl(el, dir) {
    if (!el || !el.parentNode) return;
    var typ = groupType(el);
    var sib = dir < 0 ? el.previousElementSibling : el.nextElementSibling;
    while (sib && sib.classList && sib.classList.contains('qe-group-head')) {
      if (sib.getAttribute('data-group') === typ && dir < 0) return;
      if (sib.getAttribute('data-group') !== typ) return;
      sib = dir < 0 ? sib.previousElementSibling : sib.nextElementSibling;
    }
    if (!sib || sib.classList.contains('qe-quick-add') || !sib.hasAttribute('data-line')) return;
    if (groupType(sib) !== typ) return;
    if (dir < 0) el.parentNode.insertBefore(el, sib);
    else el.parentNode.insertBefore(sib, el);
  }
  function syncSectionFold(sec) {
    if (!sec) return;
    var btn = qs(sec, ':scope > summary .qe-sec-fold, summary.qe-sec-head .qe-sec-fold');
    if (btn) btn.setAttribute('aria-expanded', sec.open ? 'true' : 'false');
  }
  function handleSectionToggle(e) {
    var sum = e.target.closest && e.target.closest('summary.qe-sec-head');
    if (!sum) return false;
    var sec = sum.closest('details.qe-sec');
    if (!sec) return false;
    var fold = e.target.closest('.qe-sec-fold');
    var onControl = e.target.closest('input, select, textarea, a, label, button, .qe-drag, .qe-up, .qe-down, .qe-del-sec, .qe-col-resizer, .qe-density-btn');
    if (fold) {
      e.preventDefault();
      sec.open = !sec.open;
      syncSectionFold(sec);
      return true;
    }
    if (onControl) {
      // Fields must keep default focus/selection. Do not preventDefault.
      return false;
    }
    // Header chrome (counts, padding, title wrapper). Manual toggle so
    // Chrome/Edge still work when the summary is display:grid or holds buttons.
    e.preventDefault();
    sec.open = !sec.open;
    syncSectionFold(sec);
    return true;
  }
  function onFormClick(e) {
    if (handleSectionToggle(e)) return;
    var tpl = e.target.closest && e.target.closest('[data-sec-template]');
    if (tpl) {
      e.preventDefault();
      applySectionTemplate(tpl.getAttribute('data-sec-template'));
      var menu = document.getElementById('qe-add-menu');
      var toggle = document.getElementById('qe-add-toggle');
      if (menu) menu.hidden = true;
      if (toggle) toggle.setAttribute('aria-expanded', 'false');
      return;
    }
    var conv = e.target.closest && e.target.closest('.qe-convert-monthly');
    if (conv) {
      e.preventDefault();
      convertMonthlyTextRow(conv.closest('tr[data-line]'));
      return;
    }
    var btn = e.target.closest('button');
    if (!btn) return;
    if (btn.classList.contains('qe-toggle')) {
      e.preventDefault();
      var row = btn.closest('[data-line]');
      var panel = row && qs(row, '.qe-expand');
      if (!panel) return;
      var on = panel.hasAttribute('hidden');
      if (on) panel.removeAttribute('hidden');
      else panel.setAttribute('hidden', '');
      btn.setAttribute('aria-expanded', on ? 'true' : 'false');
      return;
    }
    if (btn.classList.contains('qe-add-line')) {
      e.preventDefault();
      var sec = btn.closest('.qe-sec');
      var body = sec && qs(sec, 'tbody');
      if (!body) return;
      var monthly = sec && sec.id === 'qe-monthly';
      var optional = sec && (sec.id === 'qe-after' || isOptionalSection(sec));
      var row = makeItemRow({
        name: '', qty: 1,
        item_type: monthly ? 'monthly' : 'material',
        taxable: !monthly,
        monthly: !!monthly,
        optional: !!optional && sec.id === 'qe-after',
        unit: monthly ? 'mo' : '',
        autofill: true
      });
      body.appendChild(row);
      if (sec) { sec.open = true; ensureQuickAdd(sec); }
      recalc();
      growFields(row);
      var name = qs(row, '[name="line_name"]');
      if (name) name.focus();
      return;
    }
    if (btn.classList.contains('qe-up') || btn.classList.contains('qe-down')) {
      e.preventDefault();
      var dir = btn.classList.contains('qe-up') ? -1 : 1;
      var row = btn.closest('tr[data-line]');
      var sec = btn.closest('.qe-sec');
      if (row) moveEl(row, dir);
      else if (sec && sec.id !== 'qe-after' && sec.id !== 'qe-monthly') moveEl(sec, dir);
      recalc();
      return;
    }
    if (btn.classList.contains('qe-dup-row')) {
      var row = btn.closest('[data-line]');
      if (!row) return;
      var copy = row.cloneNode(true);
      copy.classList.remove('qe-quick-add');
      row.parentNode.insertBefore(copy, row.nextSibling);
      pushUndo(function () { if (copy.parentNode) copy.remove(); recalc(); });
      recalc();
    } else if (btn.classList.contains('qe-del-row')) {
      var row = btn.closest('[data-line]');
      if (!row) return;
      rememberRemoved(row);
      row.remove();
      var sec = btn.closest('.qe-sec');
      if (sec) ensureQuickAdd(sec);
      recalc();
    } else if (btn.classList.contains('qe-dup-sec')) {
      var sec = btn.closest('.qe-sec');
      if (sec && sec.id !== 'qe-after' && sec.id !== 'qe-monthly') {
        var copy = cloneSection(sec);
        if (copy) pushUndo(function () { if (copy.parentNode) copy.remove(); recalc(); });
      }
    } else if (btn.classList.contains('qe-del-sec')) {
      var sec = btn.closest('.qe-sec');
      if (!sec || sec.id === 'qe-after' || sec.id === 'qe-monthly') return;
      var count = namedLineCount(sec);
      var titleEl = qs(sec, '.qe-sec-title [name="line_name"]');
      var title = (titleEl && titleEl.value) ? titleEl.value.trim() : 'this section';
      var msg = count
        ? 'Remove ' + title + ' and its ' + count + ' line' + (count === 1 ? '' : 's') + '? This only takes it off the screen until you save.'
        : 'Remove ' + title + '?';
      if (!confirm(msg)) return;
      rememberRemoved(sec);
      sec.remove();
      recalc();
    }
  }

  function isEmptyLine(row) {
    if (!row) return true;
    return !String(val(row, 'line_name') || '').trim();
  }
  function namedLineCount(sec) {
    return qsa(sec, 'tr[data-line]').filter(function (row) { return !isEmptyLine(row); }).length;
  }
  var undoStack = [];
  function setUndoBtn() {
    var btn = document.getElementById('qe-undo');
    if (btn) btn.disabled = !undoStack.length;
  }
  function pushUndo(fn) {
    if (typeof fn !== 'function') return;
    undoStack.push(fn);
    if (undoStack.length > 30) undoStack.shift();
    setUndoBtn();
  }
  function runUndo() {
    var fn = undoStack.pop();
    setUndoBtn();
    if (fn) fn();
  }
  function rememberRemoved(el) {
    if (!el || !el.parentNode) return;
    var parent = el.parentNode;
    var next = el.nextSibling;
    var node = el;
    pushUndo(function () {
      if (next && next.parentNode === parent) parent.insertBefore(node, next);
      else parent.appendChild(node);
      growFields(node);
      recalc();
    });
  }
  document.addEventListener('click', function (e) {
    var box = document.getElementById('qe-ac');
    if (!box || box.hidden) return;
    if (box.contains(e.target) || (acState.input && acState.input === e.target)) return;
    hideAutocomplete();
  });
  function bindUndo() {
    var btn = document.getElementById('qe-undo');
    if (btn) btn.addEventListener('click', function (e) { e.preventDefault(); runUndo(); });
    document.addEventListener('keydown', function (e) {
      var z = (e.key === 'z' || e.key === 'Z');
      if (!z || !(e.metaKey || e.ctrlKey) || e.shiftKey) return;
      var tag = (e.target && e.target.tagName) || '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (!undoStack.length) return;
      e.preventDefault();
      runUndo();
    });
  }
  function gridFields(row) {
    var sels = ['.qe-qty input[name="line_qty"]', 'textarea.qe-desc-input, .qe-desc input[name="line_name"]'];
    if (showCost) sels.push('.qe-cost input[name="line_cost"]');
    sels.push('.qe-price input[name="line_sell"]');
    var out = [];
    sels.forEach(function (sel) {
      var el = qs(row, sel);
      if (el && !el.disabled && el.type !== 'hidden') out.push(el);
    });
    return out;
  }
  function focusCell(el) {
    if (!el) return;
    el.focus();
    if (el.select) try { el.select(); } catch (err) {}
  }
  function onGridKey(e) {
    if (e.key !== 'Tab' && e.key !== 'Enter' && e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    var t = e.target;
    if (!t || !t.closest) return;
    if (acVisible() && (e.key === 'Enter' || e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
      if (onAutocompleteKey(e)) return;
    }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') return;
    var row = t.closest('tr[data-line]');
    if (!row) return;
    var fields = gridFields(row);
    var i = fields.indexOf(t);
    if (i < 0) return;
    e.preventDefault();
    if (e.key === 'Tab') {
      var dir = e.shiftKey ? -1 : 1;
      if (fields[i + dir]) { focusCell(fields[i + dir]); return; }
      var next = moveToRow(row, dir, dir > 0 ? 0 : -1);
      if (!next && dir > 0) {
        var sec = row.closest('.qe-sec');
        var blank = sec && ensureQuickAdd(sec);
        if (blank && blank !== row) focusCell(gridFields(blank)[0] || qs(blank, 'textarea.qe-desc-input'));
      }
      return;
    }
    // Enter moves down (or up with Shift) in the same column.
    var dest = moveToRow(row, e.shiftKey ? -1 : 1, i);
    if (!dest && !e.shiftKey) {
      var sec = row.closest('.qe-sec');
      var blank = sec && ensureQuickAdd(sec);
      if (blank && blank !== row) {
        var ff = gridFields(blank);
        focusCell(ff[i] || ff[0] || qs(blank, 'textarea.qe-desc-input'));
      }
    }
  }
  function moveToRow(row, dir, fieldIndex) {
    var body = row.parentNode;
    if (!body) return null;
    var rows = qsa(body, 'tr[data-line]');
    var at = rows.indexOf(row);
    var next = rows[at + dir];
    if (!next) return null;
    var fields = gridFields(next);
    var idx = fieldIndex < 0 ? fields.length - 1 : fieldIndex;
    focusCell(fields[idx] || fields[0]);
    return next;
  }
  function ensureQuickAdd(sec) {
    if (!sec || sec.id === 'qe-after' || sec.id === 'qe-monthly') {
      // Still allow a blank last row in Options / Monthly.
    }
    if (!sec) return null;
    var body = qs(sec, 'tbody');
    if (!body) return null;
    var rows = qsa(body, 'tr[data-line]');
    var last = rows[rows.length - 1];
    if (last && isEmptyLine(last)) {
      last.classList.add('qe-quick-add');
      return last;
    }
    var typ = sec.id === 'qe-monthly' ? 'monthly' : 'material';
    var row = makeItemRow({ name: '', qty: 1, item_type: typ, taxable: typ === 'material', autofill: true, monthly: typ === 'monthly' });
    row.classList.add('qe-quick-add');
    body.appendChild(row);
    return row;
  }
  function catalogItems() {
    if (cfg.catalog && cfg.catalog.length) return cfg.catalog;
    var out = [];
    qsa(document, '#cat-pick option[value]').forEach(function (o) {
      if (!o.value) return;
      var sell = o.getAttribute('data-sell');
      var cost = o.getAttribute('data-cost');
      out.push({
        id: o.value,
        name: (o.textContent || '').replace(/\s+·\s+.+$/, '').trim(),
        sku: '',
        sell: sell === '' || sell == null ? null : Number(sell),
        cost: cost === '' || cost == null ? null : Number(cost),
        unit: o.getAttribute('data-unit') || '',
        category: '',
        bundle: (function () { try { return JSON.parse(o.getAttribute('data-bundle') || '[]'); } catch (err) { return []; } })()
      });
    });
    return out;
  }
  function catalogHasPrice(item) {
    return item && item.sell != null && item.sell !== '';
  }
  function acBox() {
    var box = document.getElementById('qe-ac');
    if (box) return box;
    box = document.createElement('div');
    box.id = 'qe-ac';
    box.className = 'qe-ac';
    box.hidden = true;
    box.setAttribute('role', 'listbox');
    document.body.appendChild(box);
    return box;
  }
  var acState = { items: [], index: 0, input: null };
  function acVisible() { var b = document.getElementById('qe-ac'); return !!(b && !b.hidden); }
  function hideAutocomplete() {
    var box = document.getElementById('qe-ac');
    if (box) box.hidden = true;
    acState.input = null;
    acState.items = [];
  }
  function filterCatalog(q) {
    q = String(q || '').trim().toLowerCase();
    if (q.length < 1) return [];
    var out = [];
    catalogItems().forEach(function (it) {
      var name = String(it.name || '').toLowerCase();
      var sku = String(it.sku || '').toLowerCase();
      var hit = (name.indexOf(q) >= 0 || sku.indexOf(q) >= 0);
      if (hit) out.push(it);
    });
    return out.slice(0, 8);
  }
  function showAutocomplete(input, items) {
    var box = acBox();
    acState.input = input;
    acState.items = items || [];
    acState.index = 0;
    if (!acState.items.length) { box.hidden = true; return; }
    box.innerHTML = acState.items.map(function (it, i) {
      var price = catalogHasPrice(it) ? money(it.sell) : 'Needs review';
      var meta = (it.sku ? it.sku + ' · ' : '') + price + (it.bundle && it.bundle.length ? ' · bundle' : '');
      return '<button type="button" role="option" data-ac-i="' + i + '"' + (i === 0 ? ' class="is-on"' : '') + '>' +
        '<span class="qe-ac-name">' + esc(it.name) + '</span>' +
        '<span class="qe-ac-meta">' + esc(meta) + '</span></button>';
    }).join('');
    var r = input.getBoundingClientRect();
    box.style.left = Math.round(r.left + (window.scrollX || 0)) + 'px';
    box.style.top = Math.round(r.bottom + 4 + (window.scrollY || 0)) + 'px';
    box.style.minWidth = Math.round(Math.max(260, r.width)) + 'px';
    box.hidden = false;
    qsa(box, 'button').forEach(function (b) {
      b.addEventListener('mousedown', function (e) {
        e.preventDefault();
        pickAutocomplete(Number(b.getAttribute('data-ac-i')));
      });
    });
  }
  function highlightAc(i) {
    acState.index = i;
    qsa(acBox(), 'button').forEach(function (b, n) {
      if (n === i) b.classList.add('is-on'); else b.classList.remove('is-on');
    });
  }
  function onAutocompleteKey(e) {
    if (!acVisible()) return false;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      highlightAc(Math.min(acState.index + 1, acState.items.length - 1));
      return true;
    }
    if (e.key === 'ArrowUp') {
      e.preventDefault();
      highlightAc(Math.max(acState.index - 1, 0));
      return true;
    }
    if (e.key === 'Enter') {
      e.preventDefault();
      pickAutocomplete(acState.index);
      return true;
    }
    if (e.key === 'Escape') {
      e.preventDefault();
      hideAutocomplete();
      return true;
    }
    return false;
  }
  function promoteQuickAdd(row) {
    if (!row || !row.classList.contains('qe-quick-add')) return;
    if (isEmptyLine(row)) return;
    row.classList.remove('qe-quick-add');
    var sec = row.closest('.qe-sec');
    if (sec) ensureQuickAdd(sec);
  }
  function onQuickAddInput(e) {
    var t = e.target;
    if (!t || t.name !== 'line_name') return;
    var row = t.closest && t.closest('tr[data-line]');
    if (!row) return;
    promoteQuickAdd(row);
    var items = filterCatalog(t.value);
    if (items.length) showAutocomplete(t, items);
    else hideAutocomplete();
  }
  function onQuickAddFocus(e) {
    var t = e.target;
    if (!t || t.name !== 'line_name') return;
    if (String(t.value || '').trim()) onQuickAddInput({ target: t });
  }
  function pickAutocomplete(i) {
    var item = acState.items[i];
    var input = acState.input;
    hideAutocomplete();
    if (!item || !input) return;
    var row = input.closest('tr[data-line]');
    if (!row) return;
    fillRowFromCatalog(row, item);
  }
  function markNeedsReview(row, on) {
    if (!row) return;
    if (on) {
      row.classList.add('qe-needs-review');
      var desc = qs(row, '.qe-desc');
      if (desc && !qs(desc, '.qe-review-flag')) {
        var flag = document.createElement('span');
        flag.className = 'qe-review-flag';
        flag.textContent = 'Needs review';
        desc.appendChild(flag);
      }
    } else {
      row.classList.remove('qe-needs-review');
      var flag = qs(row, '.qe-review-flag');
      if (flag) flag.remove();
    }
  }
  function fillRowFromCatalog(row, item) {
    row.classList.remove('qe-quick-add');
    setVal(row, 'line_name', item.name || '');
    setVal(row, 'line_catalog_id', item.id || '');
    setVal(row, 'line_unit', item.unit || '');
    var typ = /labor|labour|install/i.test((item.category || '') + ' ' + (item.name || '')) ? 'labor' : 'material';
    var typSel = qs(row, '[name="line_item_type"]');
    if (typSel) typSel.value = typ;
    setVal(row, 'line_item_type', typ);
    if (item.cost != null && item.cost !== '') {
      setVal(row, 'line_cost', item.cost);
      var costInp = qs(row, 'input[name="line_cost"]');
      if (costInp) costInp.setAttribute('data-manual', '1');
    }
    var sell = qs(row, '[name="line_sell"]');
    if (catalogHasPrice(item)) {
      if (sell) {
        sell.value = item.sell;
        sell.setAttribute('data-manual', '1');
      }
      markNeedsReview(row, false);
    } else {
      if (sell && String(sell.value).trim() === '') sell.value = '0';
      markNeedsReview(row, true);
    }
    if (!val(row, 'line_qty')) setVal(row, 'line_qty', 1);
    clearSavedAmount(row);
    var sec = row.closest('.qe-sec');
    var bundle = item.bundle || [];
    if (bundle.length) {
      var qty = n(val(row, 'line_qty')) || 1;
      var after = row;
      bundle.forEach(function (part) {
        if (!part || !part.name) return;
        var child = makeItemRow({
          name: part.name,
          qty: qty * (n(part.qty_ratio) || n(part.qty) || 1),
          cost: part.cost != null ? part.cost : '',
          sell: part.sell != null ? part.sell : '',
          unit: part.unit || '',
          item_type: part.item_type || 'material',
          taxable: (part.item_type || 'material') === 'material',
          bundle_parent: item.id || '',
          sell_manual: part.sell != null && part.sell !== ''
        });
        if (part.sell == null || part.sell === '') markNeedsReview(child, true);
        after.parentNode.insertBefore(child, after.nextSibling);
        after = child;
      });
    }
    if (sec) ensureQuickAdd(sec);
    growFields(row);
    recalc();
    var price = qs(row, '[name="line_sell"]');
    if (price) focusCell(price);
  }
  var SECTION_TEMPLATES = [
    {
      id: 'access-door',
      name: 'Access control door',
      parts: [
        { label: 'Reader', keys: ['card reader', 'prox reader', 'reader'] },
        { label: 'DPS', keys: ['door position', 'door contact', 'dps', 'reed switch'] },
        { label: 'REX', keys: ['request to exit', 'request-to-exit', 'pir exit', 'exit motion', 'rex'] },
        { label: 'Lock power', keys: ['lock power supply', 'lock psu', 'lock power', 'power supply'] },
        { label: 'Labor', keys: ['access install', 'door labor', 'access labor', 'install labor'], preferType: 'labor' }
      ]
    },
    {
      id: 'camera-drop',
      name: 'Camera drop',
      parts: [
        { label: 'Camera', keys: ['camera kit', '4mp camera', 'dome camera', 'bullet camera', 'camera'], bundleCompletes: true },
        { label: 'Labor', keys: ['camera install', 'install and aim', 'camera labor'], preferType: 'labor', skipIfPrevBundle: true }
      ]
    },
    {
      id: 'data-drop',
      name: 'Data drop',
      parts: [
        { label: 'Data drop', keys: ['data drop', 'cat6a', 'cat6', 'cat5e', 'cable drop', 'network drop'] },
        { label: 'Labor', keys: ['cable labor', 'pull cable', 'data labor', 'drop labor'], preferType: 'labor' }
      ]
    }
  ];
  function findCatalogPart(part) {
    var scored = [];
    catalogItems().forEach(function (it) {
      var hay = ((it.name || '') + ' ' + (it.sku || '') + ' ' + (it.category || '')).toLowerCase();
      var typ = ((it.category || '') + ' ' + (it.name || '')).toLowerCase();
      var i, key;
      for (i = 0; i < part.keys.length; i++) {
        key = part.keys[i];
        if (hay.indexOf(key) >= 0) {
          var score = 80 - i * 8 + key.length;
          if (part.preferType === 'labor' && typ.indexOf('labor') >= 0) score += 20;
          if (part.preferType === 'labor' && typ.indexOf('labor') < 0 && i === part.keys.length - 1 && key === 'labor') {
            // Generic "labor" only counts when the item looks like labor.
            if (!/labor|labour|install/.test(typ)) continue;
          }
          scored.push({ item: it, score: score });
          break;
        }
      }
    });
    scored.sort(function (a, b) { return b.score - a.score; });
    return scored.length ? scored[0].item : null;
  }
  function applySectionTemplate(id) {
    var spec = null;
    SECTION_TEMPLATES.forEach(function (s) { if (s.id === id) spec = s; });
    if (!spec) return;
    var addedBundle = false;
    var rows = [];
    spec.parts.forEach(function (part) {
      if (part.skipIfPrevBundle && addedBundle) return;
      var item = findCatalogPart(part);
      if (item) {
        if (item.bundle && item.bundle.length) addedBundle = true;
        var typ = part.preferType === 'labor' ? 'labor' : (/labor|labour|install/i.test((item.category || '') + ' ' + (item.name || '')) ? 'labor' : 'material');
        var row = makeItemRow({
          name: item.name,
          qty: 1,
          cost: item.cost != null ? item.cost : '',
          sell: catalogHasPrice(item) ? item.sell : 0,
          unit: item.unit || '',
          catalog_id: item.id,
          item_type: typ,
          taxable: typ === 'material',
          sell_manual: catalogHasPrice(item)
        });
        if (!catalogHasPrice(item)) markNeedsReview(row, true);
        rows.push(row);
        (item.bundle || []).forEach(function (b) {
          if (!b || !b.name) return;
          var child = makeItemRow({
            name: b.name,
            qty: n(b.qty_ratio) || n(b.qty) || 1,
            cost: b.cost != null ? b.cost : '',
            sell: b.sell != null ? b.sell : '',
            unit: b.unit || '',
            item_type: b.item_type || 'material',
            taxable: (b.item_type || 'material') === 'material',
            bundle_parent: item.id,
            sell_manual: b.sell != null && b.sell !== ''
          });
          if (b.sell == null || b.sell === '') markNeedsReview(child, true);
          rows.push(child);
        });
      } else {
        var typ = part.preferType === 'labor' ? 'labor' : 'material';
        var row = makeItemRow({
          name: part.label,
          qty: 1,
          cost: '',
          sell: 0,
          item_type: typ,
          taxable: typ === 'material',
          autofill: false,
          sell_manual: false
        });
        markNeedsReview(row, true);
        rows.push(row);
      }
    });
    var sec = makeSection(spec.name, rows, '', false, {});
    var box = linesBox();
    if (!box) return;
    var after = qs(box, '#qe-after');
    if (after) box.insertBefore(sec, after);
    else box.appendChild(sec);
    ensureQuickAdd(sec);
    growFields(sec);
    pushUndo(function () { if (sec.parentNode) sec.remove(); recalc(); });
    recalc();
    var first = qs(sec, 'tr[data-line] textarea.qe-desc-input');
    if (first) first.focus();
  }

  function isPricedMiscType(row) {
    var typ = itemType(row);
    return typ === 'material' || typ === 'service';
  }
  function canAutofillCost(row, costInp) {
    // Misc (non-catalog) line: price edits recalc cost unless Cost was hand-typed
    // in this session (data-typed). A saved, 0, blank or derived cost converts.
    // Catalog line: only a blank/0 cost or one derived here converts.
    if (!showCost || !costInp) return false;
    if (costInp.getAttribute('type') === 'hidden') return false;
    if (costInp.getAttribute('data-typed') === '1') return false;
    var raw = String(costInp.value).trim();
    if (raw === '' || n(raw) === 0) return true;
    if (costInp.getAttribute('data-manual') === '0') return true;
    return String(val(row, 'line_catalog_id') || '').trim() === '';
  }
  function costFromSell(sellVal) {
    if (!(markup > 0)) return 0;
    return Math.round((n(sellVal) / markup) * 100) / 100;
  }
  function applySellToCost(row) {
    if (!row || !showCost || !isPricedMiscType(row)) return;
    var costInp = qs(row, 'input[name="line_cost"]');
    var sellInp = qs(row, '[name="line_sell"]');
    if (!canAutofillCost(row, costInp) || !sellInp) return;
    var s = n(sellInp.value);
    if (s > 0) {
      costInp.value = costFromSell(s).toFixed(2);
      costInp.setAttribute('data-manual', '0');
    }
  }
  function onFormInput(e) {
    var t = e.target;
    if (!t) return;
    if (t.classList && (t.classList.contains('qe-desc-input') || t.classList.contains('qe-scope'))) growField(t);
    if (t.id === 'tax_rate') {
      taxRate = readTaxRateInput();
      recalc({ arrange: false });
      return;
    }
    if (t.id === 'qe-tax-all') {
      setTaxAll(t.checked);
      return;
    }
    if (t.id === 'quote_date') syncValidUntil();
    if (t.id === 'valid_until') {
      var manual = document.getElementById('valid_until_manual');
      var qd = document.getElementById('quote_date');
      if (manual && qd && t.value !== addDays(qd.value, validDays)) manual.value = '1';
    }
    var row = t.closest('[data-line]');
    if (t.getAttribute('data-taxable-box') != null && row) {
      setVal(row, 'line_taxable', t.checked ? '1' : '0');
      row.setAttribute('data-tax-locked', '1');
    }
    if (t.getAttribute('data-section-optional') != null) {
      var sec = t.closest('.qe-sec');
      var group = sec && sec.querySelector('[data-kind="group"]');
      if (group) setVal(group, 'line_optional', t.checked ? '1' : '0');
      if (sec) {
        if (t.checked) sec.classList.add('qe-sec-optional');
        else sec.classList.remove('qe-sec-optional');
      }
      recalc();
      return;
    }
    if (t.getAttribute('data-optional-box') != null && row) {
      setVal(row, 'line_optional', t.checked ? '1' : '0');
    }
    if (t.name === 'line_item_type' && row && row.getAttribute('data-tax-locked') !== '1') {
      var box = qs(row, '[data-taxable-box]');
      var on = defaultTaxable(t.value) === '1';
      if (box) box.checked = on;
      setVal(row, 'line_taxable', on ? '1' : '0');
    }
    if (t.name === 'line_item_type' && row && t.value === 'monthly') {
      var unit = qs(row, '[name="line_unit"]');
      if (unit && !unit.value) unit.value = 'mo';
      var sell = qs(row, '[name="line_sell"]');
      if (sell) sell.setAttribute('placeholder', 'Rate');
    }
    if (t.classList && t.classList.contains('qe-ext-input') && row) {
      var qty = n(val(row, 'line_qty')) || 1;
      var sell = qs(row, '[name="line_sell"]');
      if (sell) {
        sell.value = qty ? (Math.round((n(t.value) / qty) * 100) / 100) : n(t.value);
        sell.setAttribute('data-manual', '1');
      }
      clearSavedAmount(row);
      applySellToCost(row);
      recalc({ arrange: false });
      return;
    }
    if (t.name === 'line_qty' && row) clearSavedAmount(row);
    if (t.name === 'line_cost' && row && showCost) {
      if (!(t.dataset && t.dataset._prog)) {
        t.setAttribute('data-manual', '1');
        t.setAttribute('data-typed', '1');
      }
      var sell = qs(row, '[name="line_sell"]');
      // Every line with a cost box (not monthly): Cost drives Unit price at the org
      // markup, even over a saved price. A price typed this session is an override
      // (data-typed) until it is cleared.
      if (sell && !isMonthly(row) && sell.getAttribute('data-typed') !== '1') {
        var c = n(t.value);
        if (c > 0) {
          sell.value = (Math.round(c * markup * 100) / 100).toFixed(2);
          clearSavedAmount(row);
        }
      }
    }
    if (t.name === 'line_sell' && e.type === 'input') {
      if (t.dataset && t.dataset._prog) return;
      t.setAttribute('data-manual', '1');
      if (String(t.value).trim() === '') t.removeAttribute('data-typed');
      else t.setAttribute('data-typed', '1');
      clearSavedAmount(row);
      applySellToCost(row);
    }
    if (t.getAttribute('data-monthly-box') != null && row) {
      var typSel = qs(row, '[name="line_item_type"]');
      if (t.checked) {
        if (typSel) typSel.value = 'monthly';
        var unit = qs(row, '[name="line_unit"]');
        if (unit && !unit.value) unit.value = 'mo';
        var sell = qs(row, '[name="line_sell"]');
        if (sell) sell.setAttribute('placeholder', 'Rate');
        setVal(row, 'line_taxable', '0');
        var taxBox = qs(row, '[data-taxable-box]');
        if (taxBox) taxBox.checked = false;
      } else if (typSel && typSel.value === 'monthly') {
        typSel.value = 'material';
      }
    }
    var tool = t.closest('.qe-sec-tools');
    if (tool) {
      var sec = t.closest('.qe-sec');
      var group = sec && sec.querySelector('[data-kind="group"]');
      if (group) {
        if (t.hasAttribute('data-pkg-group-box')) setVal(group, 'line_package_group', t.value);
        if (t.hasAttribute('data-pkg-tier-box')) setVal(group, 'line_package_tier', t.value);
        if (t.hasAttribute('data-pkg-rec-box')) setVal(group, 'line_package_recommended', t.checked ? '1' : '0');
        if (t.hasAttribute('data-hide-qty-box')) setVal(group, 'line_hide_qty', t.checked ? '1' : '0');
        if (t.hasAttribute('data-hide-price-box')) setVal(group, 'line_hide_price', t.checked ? '1' : '0');
        if (t.hasAttribute('data-total-only-box')) {
          setVal(group, 'line_section_total_only', t.checked ? '1' : '0');
          setVal(group, 'line_hide_lines', t.checked ? '1' : '0');
        }
      }
    }
    if (t.name === 'line_item_type' && row) {
      var monthlyBox = qs(row, '[data-monthly-box]');
      if (monthlyBox) monthlyBox.checked = t.value === 'monthly';
    }
    if (t.id === 'qe-search') filterItems(t.value);
    var typing = !!(t.name === 'line_name' || t.name === 'line_qty' || t.name === 'line_cost'
      || t.name === 'line_sell' || t.name === 'line_notes'
      || (t.classList && (t.classList.contains('qe-desc-input') || t.classList.contains('qe-scope')
        || t.classList.contains('qe-ext-input'))));
    recalc(typing ? { arrange: false } : undefined);
  }
  function filterItems(q) {
    q = (q || '').trim().toLowerCase();
    qsa(linesBox(), '.qe-sec').forEach(function (sec) {
      var any = !q;
      qsa(sec, 'tr[data-line]').forEach(function (row) {
        var text = (row.innerText || '').toLowerCase();
        var hit = !q || text.indexOf(q) >= 0;
        row.classList.toggle('qe-filtered-out', !hit);
        row.classList.toggle('qe-hit', !!(q && hit));
        if (hit) any = true;
      });
      if (sec.id === 'qe-after') {
        var rows = qsa(sec, 'tr[data-line]');
        sec.classList.toggle('qe-filtered-out', rows.length === 0 || (q && !any));
      } else {
        var title = ((qs(sec, '[name="line_name"]') || {}).value || '').toLowerCase();
        if (q && title.indexOf(q) >= 0) {
          any = true;
          qsa(sec, 'tr[data-line]').forEach(function (row) { row.classList.remove('qe-filtered-out'); });
        }
        sec.classList.toggle('qe-filtered-out', !any);
        if (q && any) sec.open = true;
      }
    });
  }
  function onTemplate(e) {
    var btn = e.target.closest('[data-template]');
    if (!btn) return;
    var area = document.getElementById('clarifications');
    if (!area) return;
    var body = btn.getAttribute('data-template') || '';
    var prefix = area.value && !/\n$/.test(area.value) ? '\n' : '';
    if (body && area.value.indexOf(body) >= 0) return;
    area.value = (area.value || '') + prefix + (body.indexOf('- ') === 0 ? body : ('- ' + body));
    if (body && body.slice(-1) !== '.') {
      /* keep as-is */
    }
    area.dispatchEvent(new Event('input', { bubbles: true }));
  }
  function fileImport(e) {
    var f = e.target.files && e.target.files[0];
    if (!f) return;
    var reader = new FileReader();
    reader.onload = function () {
      var area = document.getElementById('qe-import-text');
      if (area) area.value = String(reader.result || '');
      window.foImportLines();
    };
    reader.readAsText(f);
    e.target.value = '';
  }
  var f = form();
  if (f) {
    f.addEventListener('click', onFormClick);
    f.addEventListener('input', onFormInput);
    f.addEventListener('change', onFormInput);
    f.addEventListener('keydown', onGridKey);
    f.addEventListener('input', onQuickAddInput);
    f.addEventListener('focusin', onQuickAddFocus);
    f.addEventListener('focusout', function (e) {
      var t = e.target;
      if (!t || !t.closest) return;
      if (!t.closest('tr[data-line], .qe-sec-head')) return;
      var next = e.relatedTarget;
      if (next && next.closest && next.closest('tr[data-line]') === t.closest('tr[data-line]')) return;
      recalc();
    });
  }
  var tbox = document.getElementById('qe-template-box');
  if (tbox) tbox.addEventListener('click', onTemplate);
  var file = document.getElementById('qe-import-file');
  if (file) file.addEventListener('change', fileImport);

  window.foShowImport = function () {
    var box = document.getElementById('qe-import');
    if (box) box.hidden = !box.hidden;
    var menu = document.getElementById('qe-add-menu');
    if (menu && box && !box.hidden) menu.hidden = false;
  };
  (function bindAddMenu() {
    var btn = document.getElementById('qe-add-toggle');
    var menu = document.getElementById('qe-add-menu');
    if (!btn || !menu) return;
    btn.addEventListener('click', function (e) {
      e.preventDefault();
      var on = menu.hidden;
      menu.hidden = !on;
      btn.setAttribute('aria-expanded', on ? 'true' : 'false');
    });
    document.addEventListener('click', function (e) {
      if (menu.hidden) return;
      if (btn.contains(e.target) || menu.contains(e.target)) return;
      menu.hidden = true;
      btn.setAttribute('aria-expanded', 'false');
    });
  })();

  qsa(document, 'details.qe-sec').forEach(syncSectionFold);
  bindDnD();
  bindGridPrefs();
  bindPhoneLayout();
  bindColResize();
  bindUndo();
  qsa(linesBox() || document, '.qe-sec').forEach(ensureQuickAdd);
  growFields(document);
  recalc();
  window.addEventListener('resize', syncSecSticky);


  function syncSecSticky() {
    var f = form();
    if (!f) return;
    var h = 56;
    qsa(f, '.qe-sec > summary.qe-sec-head').forEach(function (sum) {
      var nh = Math.ceil(sum.getBoundingClientRect().height);
      if (nh > h) h = nh;
    });
    f.style.setProperty('--qe-sec-sticky-h', h + 'px');
  }
  function growField(el) {
    if (!el || el.tagName !== 'TEXTAREA') return;
    el.style.height = 'auto';
    var next = Math.max(el.scrollHeight, el.offsetHeight || 0);
    if (!next) next = el.scrollHeight;
    el.style.height = next + 'px';
  }
  function growFields(root) {
    qsa(root || document, 'textarea.qe-desc-input, textarea.qe-scope').forEach(growField);
  }
  function gridPrefKey() {
    return 'fieldops-qe-grid:v2:' + String(cfg.userId || 'local');
  }
  function loadGridPrefs() {
    try {
      var raw = localStorage.getItem(gridPrefKey());
      var data = raw ? JSON.parse(raw) : {};
      if (!data || typeof data !== 'object') data = {};
      if (data.density !== 'comfortable') data.density = 'compact';
      if (!data.cols || typeof data.cols !== 'object') data.cols = {};
      return data;
    } catch (err) {
      return { density: 'compact', cols: {} };
    }
  }
  function saveGridPrefs(prefs) {
    try { localStorage.setItem(gridPrefKey(), JSON.stringify(prefs)); } catch (err) {}
  }
  function applyGridPrefs(prefs) {
    var f = form();
    if (!f) return;
    f.classList.toggle('is-comfortable', prefs.density === 'comfortable');
    qsa(f, '.qe-density-btn').forEach(function (btn) {
      btn.setAttribute('aria-pressed', btn.getAttribute('data-density') === prefs.density ? 'true' : 'false');
    });
    var cols = prefs.cols || {};
    ['qty', 'cost', 'price', 'ext', 'desc'].forEach(function (name) {
      var val = cols[name];
      if (val && isFinite(val) && val > 0) {
        f.style.setProperty('--qe-col-' + name, Math.round(val) + 'px');
      } else if (name === 'desc') {
        f.style.removeProperty('--qe-col-desc');
      }
    });
    if (cols.desc && isFinite(cols.desc) && cols.desc > 0) {
      var descPx = Math.round(cols.desc) + 'px';
      f.style.setProperty('--qe-col-desc-track', 'minmax(8rem,' + descPx + ')');
    } else {
      f.style.removeProperty('--qe-col-desc-track');
    }
    growFields(f);
  }
  function phoneLayoutOn() {
    return !!(window.matchMedia && window.matchMedia('(max-width:700px)').matches);
  }
  function syncSectionPhoneChrome(sec, on) {
    if (!sec) return;
    var meta = qs(sec, '.qe-sec-head .qe-sec-meta') || qs(sec, 'summary .qe-sec-meta');
    var body = qs(sec, ':scope > .qe-sec-body');
    if (!meta || !body) return;
    var box = qs(body, ':scope > .qe-sec-breakdown');
    if (on) {
      if (!box) {
        box = document.createElement('div');
        box.className = 'qe-sec-breakdown';
        body.insertBefore(box, body.firstChild);
      }
      Array.from(meta.children).forEach(function (n) {
        if (!n.classList.contains('qe-sec-total')) box.appendChild(n);
      });
    } else if (box) {
      var total = qs(meta, '.qe-sec-total');
      Array.from(box.children).forEach(function (n) {
        if (n.classList.contains('qe-sec-actions') || n.classList.contains('qe-margin-chip')) {
          meta.appendChild(n);
        } else if (total) {
          meta.insertBefore(n, total);
        } else {
          meta.appendChild(n);
        }
      });
      box.parentNode.removeChild(box);
    }
  }
  function syncPhoneLayout() {
    var f = form();
    if (!f) return;
    var on = phoneLayoutOn();
    f.classList.toggle('is-phone', on);
    var tabs = document.querySelector('.fo-tabs');
    if (tabs && on) {
      var th = Math.ceil(tabs.getBoundingClientRect().height);
      if (th > 0) document.documentElement.style.setProperty('--qe-tabs-clear', th + 'px');
    } else {
      document.documentElement.style.removeProperty('--qe-tabs-clear');
    }
    var sticky = document.getElementById('qe-totals') || qs(f, '.qe-sticky');
    var save = qs(f, '.qe-save-row');
    if (sticky && save) {
      if (on && save.parentElement !== sticky) sticky.appendChild(save);
      else if (!on && save.parentElement === sticky && sticky.parentElement) {
        sticky.parentElement.insertBefore(save, sticky);
      }
    }
    qsa(f, '.qe-sec').forEach(function (sec) { syncSectionPhoneChrome(sec, on); });
    syncSendSheet(on);
  }
  function syncSendSheet(on) {
    var note = document.getElementById('qe-send-note');
    var head = document.querySelector('.plat-head');
    var open = !!(on && note && !note.hidden);
    document.documentElement.classList.toggle('qe-send-open', open);
    if (on && head) {
      var top = Math.ceil(head.getBoundingClientRect().bottom) + 8;
      if (top > 0) document.documentElement.style.setProperty('--qe-send-sheet-top', top + 'px');
    } else {
      document.documentElement.style.removeProperty('--qe-send-sheet-top');
    }
  }
  function bindPhoneLayout() {
    syncPhoneLayout();
    if (window.matchMedia) {
      var mq = window.matchMedia('(max-width:700px)');
      if (mq.addEventListener) mq.addEventListener('change', syncPhoneLayout);
      else if (mq.addListener) mq.addListener(syncPhoneLayout);
    }
    if (!window.__qePhoneResize) {
      window.__qePhoneResize = true;
      window.addEventListener('resize', function () { syncPhoneLayout(); });
    }
    var box = linesBox();
    if (box && box.getAttribute('data-phone-obs') !== '1') {
      box.setAttribute('data-phone-obs', '1');
      var t;
      if (window.MutationObserver) {
        new MutationObserver(function () {
          clearTimeout(t);
          t = setTimeout(syncPhoneLayout, 50);
        }).observe(box, { childList: true, subtree: false });
      }
    }
    var note = document.getElementById('qe-send-note');
    if (note && note.getAttribute('data-phone-obs') !== '1') {
      note.setAttribute('data-phone-obs', '1');
      if (window.MutationObserver) {
        new MutationObserver(function () { syncPhoneLayout(); }).observe(note, { attributes: true, attributeFilter: ['hidden'] });
      }
    }
  }
  function bindGridPrefs() {
    var f = form();
    if (!f) return;
    var prefs = loadGridPrefs();
    applyGridPrefs(prefs);
    f.addEventListener('click', function (e) {
      var btn = e.target.closest && e.target.closest('.qe-density-btn');
      if (!btn) return;
      e.preventDefault();
      prefs.density = btn.getAttribute('data-density') === 'comfortable' ? 'comfortable' : 'compact';
      applyGridPrefs(prefs);
      saveGridPrefs(prefs);
    });
  }
  function bindColResize() {
    var f = form();
    if (!f || f.getAttribute('data-col-resize') === '1') return;
    f.setAttribute('data-col-resize', '1');
    var drag = null;
    function colEl(name) {
      return f.querySelector('.qe-table thead th[data-col="' + name + '"]') ||
        f.querySelector('.qe-table thead th.qe-' + name);
    }
    f.addEventListener('mousedown', function (e) {
      var handle = e.target.closest && e.target.closest('.qe-col-resizer');
      if (!handle) return;
      e.preventDefault();
      e.stopPropagation();
      var name = handle.getAttribute('data-col');
      var th = handle.closest('th');
      if (!name || !th) return;
      drag = { name: name, startX: e.clientX, startW: th.getBoundingClientRect().width, handle: handle };
      handle.classList.add('is-drag');
    });
    window.addEventListener('mousemove', function (e) {
      if (!drag) return;
      var w = Math.max((drag.name === 'qty' || drag.name === 'cost') ? 40 : (drag.name === 'desc' ? 120 : 52), drag.startW + (e.clientX - drag.startX));
      if (drag.name === 'qty' || drag.name === 'cost') w = Math.min(w, 140);
      if (drag.name === 'price' || drag.name === 'ext') w = Math.min(w, 200);
      f.style.setProperty('--qe-col-' + drag.name, Math.round(w) + 'px');
      if (drag.name === 'desc') f.style.setProperty('--qe-col-desc-track', 'minmax(8rem,' + Math.round(w) + 'px)');
    });
    window.addEventListener('mouseup', function () {
      if (!drag) return;
      drag.handle.classList.remove('is-drag');
      var prefs = loadGridPrefs();
      prefs.cols = prefs.cols || {};
      var th = colEl(drag.name);
      if (th) prefs.cols[drag.name] = Math.round(th.getBoundingClientRect().width);
      saveGridPrefs(prefs);
      drag = null;
    });
  }


  function convertMonthlyTextRow(row) {
    if (!row) return;
    var rateRaw = row.getAttribute('data-monthly-rate');
    var rate = (rateRaw !== null && String(rateRaw).trim() !== '') ? rateRaw : '';
    var next = makeItemRow({
      name: val(row, 'line_name'),
      description: val(row, 'line_description'),
      qty: val(row, 'line_qty') || 1,
      cost: val(row, 'line_cost'),
      sell: rate,
      item_type: 'monthly',
      monthly: true,
      unit: 'mo',
      taxable: false,
      sell_manual: rate !== ''
    });
    var parent = row.parentNode;
    parent.insertBefore(next, row);
    var old = row;
    row.remove();
    pushUndo(function () {
      if (next.parentNode) next.parentNode.insertBefore(old, next);
      if (next.parentNode) next.remove();
      recalc();
    });
    growFields(next);
    recalc();
    var sell = qs(next, '[name="line_sell"]');
    if (sell) {
      sell.focus();
      if (sell.select) try { sell.select(); } catch (err) {}
    }
  }
  function dropLineEl() {
    var el = document.getElementById('qe-drop-line');
    if (el) return el;
    el = document.createElement('div');
    el.id = 'qe-drop-line';
    el.className = 'qe-drop-line';
    el.hidden = true;
    document.body.appendChild(el);
    return el;
  }
  function hideDropLine() {
    var el = document.getElementById('qe-drop-line');
    if (!el) return;
    el.hidden = true;
    if (el.parentNode) el.parentNode.removeChild(el);
    document.body.appendChild(el);
  }
  function placeDropLine(parent, before) {
    var el = dropLineEl();
    el.hidden = false;
    if (!parent) return el;
    if (before && before.parentNode === parent) parent.insertBefore(el, before);
    else parent.appendChild(el);
    return el;
  }
  function applySectionMembership(row, sec) {
    if (!row || !sec) return;
    if (sec.id === 'qe-monthly') {
      var typ = qs(row, 'select[name="line_item_type"]');
      if (typ) {
        typ.removeAttribute('name');
        typ.disabled = true;
        typ.style.display = 'none';
      }
      var hidden = qs(row, 'input[type="hidden"][name="line_item_type"]');
      if (!hidden) {
        hidden = document.createElement('input');
        hidden.type = 'hidden';
        hidden.name = 'line_item_type';
        row.appendChild(hidden);
      }
      hidden.value = 'monthly';
      row.setAttribute('data-type', 'monthly');
      var box = qs(row, '[data-monthly-box]');
      if (box) box.checked = true;
      if (!val(row, 'line_unit')) setVal(row, 'line_unit', 'mo');
      var sell = qs(row, '[name="line_sell"]');
      if (sell) sell.setAttribute('placeholder', 'Rate');
      var taxBox = qs(row, '[data-taxable-box]');
      if (taxBox) taxBox.checked = false;
      setVal(row, 'line_taxable', '0');
    } else if (val(row, 'line_item_type') === 'monthly' || kindOf(row) === 'monthly') {
      var typ = qs(row, 'select.qe-type-sel');
      var hidden = qs(row, 'input[type="hidden"][name="line_item_type"]');
      if (hidden) hidden.parentNode.removeChild(hidden);
      if (typ) {
        typ.setAttribute('name', 'line_item_type');
        typ.disabled = false;
        typ.style.display = '';
        typ.value = 'material';
      }
      setVal(row, 'line_item_type', 'material');
      row.setAttribute('data-type', 'material');
      var box = qs(row, '[data-monthly-box]');
      if (box) box.checked = false;
      if ((val(row, 'line_unit') || '').toLowerCase() === 'mo') setVal(row, 'line_unit', '');
      var sell = qs(row, '[name="line_sell"]');
      if (sell) sell.removeAttribute('placeholder');
    }
    if (sec.id === 'qe-after') {
      setVal(row, 'line_optional', '1');
      var opt = qs(row, '[data-optional-box]');
      if (opt) opt.checked = true;
    }
  }
  function lineDropTarget(clientY, ev, dragEl) {
    var sec = ev.target && ev.target.closest && ev.target.closest('.qe-sec');
    if (!sec) return null;
    if (dragEl.classList.contains('qe-monthly-display') && sec.id !== 'qe-monthly') return null;
    var tbody = qs(sec, 'tbody');
    if (!tbody) return null;
    var typ = groupType(dragEl);
    if (sec.id === 'qe-monthly' || typ === 'monthly') {
      if (sec.id !== 'qe-monthly') return null;
      var rows = qsa(tbody, 'tr[data-line]').filter(function (r) {
        return r !== dragEl && !r.classList.contains('qe-quick-add');
      });
      var quick = qs(tbody, 'tr.qe-quick-add');
      var row = ev.target.closest && ev.target.closest('tr[data-line]');
      if (!row || row === dragEl || row.classList.contains('qe-quick-add')) {
        return { parent: tbody, before: quick || null, sec: sec };
      }
      var rect = row.getBoundingClientRect();
      var before = (clientY - rect.top) < rect.height / 2;
      var node = before ? row : row.nextSibling;
      if (node && node.id === 'qe-drop-line') node = node.nextSibling;
      return { parent: tbody, before: node, sec: sec };
    }
    var quick = qs(tbody, 'tr.qe-quick-add');
    var groupRows = qsa(tbody, 'tr.qe-line[data-line]:not(.qe-quick-add)').filter(function (r) {
      return r !== dragEl && groupType(r) === typ;
    });
    var over = ev.target.closest && ev.target.closest('tr');
    if (over && over !== dragEl && over.classList.contains('qe-line') && !over.classList.contains('qe-quick-add') && groupType(over) === typ) {
      var rect = over.getBoundingClientRect();
      var before = (clientY - rect.top) < rect.height / 2;
      var node = before ? over : over.nextSibling;
      if (node && node.id === 'qe-drop-line') node = node.nextSibling;
      return { parent: tbody, before: node, sec: sec };
    }
    if (over && over.classList.contains('qe-group-head')) {
      if (over.getAttribute('data-group') !== typ) return null;
      return { parent: tbody, before: over.nextSibling, sec: sec };
    }
    var before = quick || null;
    if (groupRows.length) before = groupRows[groupRows.length - 1].nextSibling;
    else {
      var head = qs(tbody, 'tr.qe-group-head[data-group="' + typ + '"]');
      if (head) before = head.nextSibling;
    }
    return { parent: tbody, before: before, sec: sec };
  }
  function sectionDropTarget(clientY, ev, dragEl) {
    var over = ev.target && ev.target.closest && ev.target.closest('.qe-sec');
    if (!over || over === dragEl) return null;
    if (over.id === 'qe-after' || over.id === 'qe-monthly') return null;
    if (dragEl.id === 'qe-after' || dragEl.id === 'qe-monthly') return null;
    var box = linesBox();
    if (!box || !over.parentNode) return null;
    var rect = over.getBoundingClientRect();
    var before = (clientY - rect.top) < rect.height / 2;
    var node = before ? over : over.nextSibling;
    if (node && node.id === 'qe-drop-line') node = node.nextSibling;
    return { parent: over.parentNode, before: node, sec: null };
  }
  function bindDnD() {
    var box = linesBox();
    if (!box || box.getAttribute('data-dnd') === '1') return;
    box.setAttribute('data-dnd', '1');
    var dragEl = null;
    var dragKind = null;
    var lastSpot = null;
    function startDrag(el, kind) {
      dragEl = el;
      dragKind = kind;
      lastSpot = null;
      dragEl.classList.add('qe-dragging');
    }
    function preview(spot) {
      lastSpot = spot;
      if (!spot) { hideDropLine(); return; }
      placeDropLine(spot.parent, spot.before);
    }
    function finish(dropped) {
      var el = dragEl;
      var kind = dragKind;
      var spot = lastSpot;
      hideDropLine();
      if (el) el.classList.remove('qe-dragging');
      dragEl = null;
      dragKind = null;
      lastSpot = null;
      if (!dropped || !el || !spot || !spot.parent) { recalc(); return; }
      var srcSec = el.closest && el.closest('.qe-sec');
      spot.parent.insertBefore(el, spot.before || null);
      if (kind === 'line' && spot.sec) applySectionMembership(el, spot.sec);
      if (srcSec) ensureQuickAdd(srcSec);
      if (spot.sec) { spot.sec.open = true; ensureQuickAdd(spot.sec); }
      recalc();
    }
    box.addEventListener('dragstart', function (e) {
      if (e.target.closest && e.target.closest('.qe-up, .qe-down, .qe-col-resizer')) {
        e.preventDefault();
        return;
      }
      var handle = e.target.closest && (e.target.closest('.qe-sec-drag') || e.target.closest('.qe-drag'));
      if (!handle) { e.preventDefault(); return; }
      if (handle.closest && handle.closest('tr.qe-quick-add')) { e.preventDefault(); return; }
      var kind = handle.classList.contains('qe-sec-drag') ? 'sec' : 'line';
      var el = kind === 'sec' ? handle.closest('.qe-sec') : handle.closest('tr[data-line]');
      if (!el) { e.preventDefault(); return; }
      startDrag(el, kind);
      e.dataTransfer.effectAllowed = 'move';
      try { e.dataTransfer.setData('text/plain', 'row'); } catch (err) {}
    });
    box.addEventListener('dragover', function (e) {
      if (!dragEl) return;
      e.preventDefault();
      var spot = dragKind === 'sec' ? sectionDropTarget(e.clientY, e, dragEl) : lineDropTarget(e.clientY, e, dragEl);
      preview(spot);
    });
    box.addEventListener('drop', function (e) {
      e.preventDefault();
      finish(true);
    });
    box.addEventListener('dragend', function () {
      if (dragEl) finish(false);
    });
    // Touch: same drop line and move, no HTML5 DnD.
    var touch = null;
    box.addEventListener('touchstart', function (e) {
      var t = e.target;
      if (window.matchMedia && window.matchMedia('(max-width:700px)').matches) return;
      if (t.closest && t.closest('.qe-up, .qe-down, .qe-col-resizer')) return;
      var handle = t.closest && (t.closest('.qe-sec-drag') || t.closest('.qe-drag'));
      if (!handle) return;
      if (handle.closest && handle.closest('tr.qe-quick-add')) return;
      var kind = handle.classList.contains('qe-sec-drag') ? 'sec' : 'line';
      var el = kind === 'sec' ? handle.closest('.qe-sec') : handle.closest('tr[data-line]');
      if (!el) return;
      startDrag(el, kind);
      touch = true;
    }, { passive: true });
    box.addEventListener('touchmove', function (e) {
      if (!touch || !dragEl) return;
      var pt = e.touches && e.touches[0];
      if (!pt) return;
      e.preventDefault();
      var ev = { target: document.elementFromPoint(pt.clientX, pt.clientY) || e.target, clientY: pt.clientY };
      if (!ev.target) return;
      var spot = dragKind === 'sec' ? sectionDropTarget(pt.clientY, ev, dragEl) : lineDropTarget(pt.clientY, ev, dragEl);
      preview(spot);
    }, { passive: false });
    box.addEventListener('touchend', function () {
      if (!touch) return;
      touch = false;
      finish(true);
    });
  }

})();
