const $ = (id) => document.getElementById(id);
let token = sessionStorage.getItem('admin') ?? '';
let inbound = '';

function el(tag, cls, ...kids) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  n.append(...kids.filter((k) => k !== null));
  return n;
}
function button(label, cls, fn) {
  const b = el('button', 'small ' + cls, label);
  b.onclick = async () => { try { await fn(); await refresh(); } catch (e) { alert(e.message); } };
  return b;
}
async function api(path, method = 'GET', body) {
  const res = await fetch('/api/admin' + path, {
    method,
    headers: { Authorization: 'Bearer ' + token, ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body && JSON.stringify(body),
  });
  const out = await res.json();
  if (!res.ok) throw Object.assign(new Error(out.error), { status: res.status });
  return out;
}
function table(node, head, rows, empty) {
  if (!rows.length) return node.replaceChildren(el('tr', '', el('td', '', empty)));
  node.replaceChildren(el('tr', '', ...head.map((h) => el('th', '', h))), ...rows.map((r) => el('tr', '', ...r.map((c) => (c instanceof Node ? el('td', '', c) : el('td', '', String(c ?? '')))))));
}
const clock = (at) => new Date(at * 1000).toLocaleTimeString();

async function refresh() {
  const d = await api('/overview');
  $('login').hidden = true;
  $('app').hidden = false;
  $('online').textContent = `${d.online.length} online` + (d.online.length ? ': ' + d.online.slice(0, 8).map((p) => p.name).join(', ') : '');
  inbound = location.origin + d.inbound;
  $('inbound').value = inbound;

  $('webhooks').replaceChildren(...d.webhooks.map((w) => el('div', 'item',
    el('div', '', w.url, el('small', '', w.events.join(', ')), w.enabled ? null : el('small', 'bad', 'Off'),
      w.queued || w.dropped ? el('small', '', `${w.queued} waiting, ${w.dropped} dropped`) : null),
    button('Test', '', () => api(`/webhooks/${w.id}/test`, 'POST')),
    button(w.enabled ? 'Turn off' : 'Turn on', '', () => api(`/webhooks/${w.id}`, 'PATCH', { enabled: !w.enabled })),
    button('Delete', 'danger', async () => { if (confirm(`Delete the webhook to ${w.url}?`)) await api(`/webhooks/${w.id}`, 'DELETE'); }))));
  table($('deliveries'), ['Time', 'Event', 'Result', 'Tries', 'Took'], d.deliveries.map((x) => [
    clock(x.at), x.event, el('span', x.ok ? 'ok' : 'bad', x.ok ? `Delivered (${x.status})` : `Failed (${x.status ?? x.error})`), x.attempts, x.ms + ' ms']), 'Nothing sent yet.');

  $('plugins').replaceChildren(...d.plugins.map((p) => el('div', 'item',
    el('div', '', p.name, el('small', '', p.doc), p.error ? el('small', 'bad', p.error) : null),
    button(p.enabled ? 'Turn off' : 'Turn on', '', () => api(`/plugins/${p.name}`, 'POST', { enabled: !p.enabled })))));
  table($('hooks'), ['Hook', 'Kind', 'Plugin', 'Calls', 'Errors', 'Avg'], d.hooks.map((h) => [
    h.event, h.kind, h.plugin, h.calls, el('span', h.errors ? 'bad' : '', h.tripped ? `${h.errors}, switched off: ${h.lastError}` : String(h.errors)), h.avgMs + ' ms']), 'No hooks registered.');

  const events = d.events.filter((e) => !$('hide-balls').checked || !e.event.startsWith('ball.'));
  $('events').replaceChildren(...events.map((e) => el('div', '', clock(e.at) + ' ', el('b', '', e.event), ` ${e.player?.name ?? ''} ${JSON.stringify(e.data)}`)));
  table($('catalogue'), ['Name', 'Kind', 'What it carries'], [
    ...Object.entries(d.catalogue.filters).map(([k, v]) => [k, 'filter', v]),
    ...Object.entries(d.catalogue.actions).map(([k, v]) => [k, 'action, webhook', v])], '');
}

$('login').onsubmit = async (e) => {
  e.preventDefault();
  token = $('token').value.trim();
  try {
    await refresh();
    sessionStorage.setItem('admin', token);
  } catch (err) { $('login-error').textContent = err.status === 401 ? 'That token is not right.' : err.message; }
};
$('new-hook').onsubmit = async (e) => {
  e.preventDefault();
  const form = e.target;
  try {
    const w = await api('/webhooks', 'POST', { url: form.url.value, events: form.events.value.split(',').map((s) => s.trim()).filter(Boolean) });
    $('secret').hidden = false;
    $('secret').textContent = `Signing secret, shown only once: ${w.secret}`;
    form.reset();
    refresh();
  } catch (err) { alert(err.message); }
};
$('reload').onclick = () => api('/plugins/reload', 'POST').then(refresh);
$('rotate').onclick = () => { if (confirm('Replace the address? The old one stops working.')) api('/inbound/rotate', 'POST').then(refresh); };
const fire = (body) => async () => {
  const res = await fetch(inbound, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const out = await res.json();
  $('try-result').textContent = res.ok ? `Sent to ${out.players} player${out.players === 1 ? '' : 's'}.` : out.error;
};
$('try-ball').onclick = fire({ action: 'ball', tier: 2, text: 'A Tier II ball from the admins!' });
$('try-boost').onclick = fire({ action: 'boost', mult: 2, seconds: 30, text: '2x boost!' });

if (token) refresh().catch(() => sessionStorage.removeItem('admin'));
setInterval(() => { if (!$('app').hidden && !document.hidden) refresh().catch(() => {}); }, 2000);
