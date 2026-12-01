(function () {
  // Send to client: builds a message for Roland's own email or text app.
  // The app sends nothing.
  var b = document.getElementById('qe-send-client');
  var cfgEl = document.getElementById('qe-send-cfg');
  if (!b || !cfgEl) return;
  var cfg = {};
  try { cfg = JSON.parse(cfgEl.textContent || '{}'); } catch (e) { cfg = {}; }
  var note = document.getElementById('qe-send-note');
  var msg = note.querySelector('.qe-send-msg');
  var urlIn = note.querySelector('.qe-send-url');
  var to = document.getElementById('qe-send-to');
  var subj = document.getElementById('qe-send-subject');
  var body = document.getElementById('qe-send-body');
  var mail = document.getElementById('qe-send-mail');
  var sms = document.getElementById('qe-send-sms');
  var copyBtn = document.getElementById('qe-send-copy');
  var link = '';
  var isPhone = (window.matchMedia && window.matchMedia('(pointer: coarse)').matches) || window.innerWidth <= 700;
  if (!isPhone) note.classList.add('qe-send-sms-off');

  function fill(tpl) {
    return String(tpl || '')
      .split('{client}').join(cfg.client || 'there')
      .split('{quote}').join(cfg.quote || '')
      .split('{org}').join(cfg.org || '')
      .split('{link}').join(link);
  }
  function mailtoHref(toAddr, subject, text) {
    return 'mailto:' + encodeURIComponent(toAddr || '').replace(/%40/g, '@') +
      '?subject=' + encodeURIComponent(subject || '') + '&body=' + encodeURIComponent(text || '');
  }
  function smsHref(phone, text) {
    var num = String(phone || '').replace(/[^0-9+]/g, '');
    return 'sms:' + num + '?body=' + encodeURIComponent(text || '');
  }
  window.foSendHrefs = { mailto: mailtoHref, sms: smsHref };
  function refresh() {
    mail.setAttribute('href', mailtoHref(to.value, subj.value, body.value));
    sms.setAttribute('href', smsHref(cfg.phone, body.value));
  }
  function remember() {
    var fd = new FormData();
    fd.append('message', body.value);
    fd.append('link', link);
    fd.append('client', cfg.client || '');
    try { fetch('/quotes/' + cfg.qid + '/send-template', { method: 'POST', body: fd, credentials: 'same-origin' }); } catch (e) {}
  }
  function say(t) { msg.textContent = t; }
  function open(url) {
    link = url;
    urlIn.value = url;
    if (!to.value) to.value = cfg.to || '';
    subj.value = subj.value || cfg.subject || '';
    body.value = fill(cfg.template);
    refresh();
    note.hidden = false;
    say('Client link is ready. Edit the message, then open your email or text app.');
  }
  function go(confirmed) {
    var fd = new FormData();
    if (confirmed) fd.append('confirm', '1');
    b.disabled = true;
    fetch('/quotes/' + cfg.qid + '/client-link', { method: 'POST', body: fd, credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        b.disabled = false;
        if (d.needs_confirm) {
          var q = d.state === 'expired'
            ? 'This client link expired. Make a new link?'
            : 'This client link was turned off. Make a new link? The old link stays off.';
          if (window.confirm(q)) go(true);
          return;
        }
        if (!d.url) { note.hidden = false; say(d.error || 'Could not make the link.'); return; }
        open(d.url);
      })
      .catch(function () { b.disabled = false; note.hidden = false; say('Could not reach the server. Try again.'); });
  }
  b.addEventListener('click', function () { go(false); });
  [to, subj, body].forEach(function (el) { el.addEventListener('input', refresh); });
  mail.addEventListener('click', function () { refresh(); remember(); });
  sms.addEventListener('click', function () { refresh(); remember(); });
  copyBtn.addEventListener('click', function () {
    var ok = 'Link copied. Paste it into your email or text. The app does not send anything.';
    var fail = 'Copy this link and paste it into your email or text. The app does not send anything.';
    try {
      navigator.clipboard.writeText(link).then(function () { say(ok); }, function () { say(fail); urlIn.select(); });
    } catch (e) { say(fail); urlIn.select(); }
  });
  document.getElementById('qe-send-close').addEventListener('click', function () { note.hidden = true; });
})();
