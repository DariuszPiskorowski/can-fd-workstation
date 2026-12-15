'use strict';
const $ = s => document.querySelector(s);
// All content is inserted as text nodes, never HTML: file names, frames and AI text are untrusted.
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter(c => c !== null && c !== undefined));
  return node;
}
async function api(path, body) {
  const options = body === undefined ? {} : {
    method: 'POST',
    headers: { 'X-CAN-UI': '1', ...(body instanceof FormData ? {} : { 'Content-Type': 'application/json' }) },
    body: body instanceof FormData ? body : JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}
const act = fn => async (...args) => { try { await fn(...args); } catch (e) { alert(e.message); } };

/* ---------- left column ---------- */
let projects = [], uploadFolder = '';

async function loadTree() {
  const tree = await api('/api/files');
  const fileRow = (folder, name) => el('div', { className: 'row' },
    el('span', { className: 'name', textContent: '· ' + name, title: name, onclick: act(() => openFile(folder, name)) }),
    el('button', { textContent: '✕', title: 'Usuń', onclick: act(() => remove(folder, name)) }));
  const folders = tree.folders.map(f => el('div', { className: 'folder' + (projects.includes(f.name) ? ' active' : '') },
    el('div', { className: 'row' },
      el('span', { className: 'name', textContent: '▸ ' + f.name, title: 'Włącz/wyłącz projekt dla AI', onclick: act(() => toggle(f.name)) }),
      el('button', { textContent: '+', title: 'Nowy plik', onclick: act(() => newFile(f.name)) }),
      el('button', { textContent: '⇪', title: 'Wgraj', onclick: () => pick(f.name) }),
      el('button', { textContent: '✕', title: 'Usuń folder', onclick: act(() => remove(f.name, null)) })),
    el('div', { className: 'files' }, ...f.files.map(n => fileRow(f.name, n)))));
  $('#tree').replaceChildren(
    el('div', { className: 'hint', textContent: 'Zawsze czytane przez AI:' }),
    ...tree.files.map(n => fileRow('', n)),
    el('div', { className: 'hint', textContent: 'Projekty: czytane po kliknięciu lub gdy napiszesz nazwę folderu.' }),
    ...folders);
}
const toggle = name => api('/api/projects', {
  projects: projects.includes(name) ? projects.filter(p => p !== name) : [...projects, name] });

async function remove(folder, name) {
  if (!confirm(`Przenieść do kosza: ${name || 'folder ' + folder}?`)) return;
  await api('/api/delete', { folder, name });
  await loadTree();
}
async function newFile(folder) {
  const name = prompt('Nazwa pliku:', 'notatka.txt');
  if (!name) return;
  const saved = await api('/api/file', { folder, name, text: '' });
  await loadTree();
  await openFile(folder, saved.name);
}
async function openFile(folder, name) {
  const file = await api('/api/file?' + new URLSearchParams({ folder, name }));
  $('#editorTitle').textContent = (folder ? folder + '/' : '') + name + (file.editable ? '' : ' (podgląd)');
  $('#editorText').value = file.text;
  $('#editorText').readOnly = !file.editable;
  $('#editorSave').hidden = !file.editable;
  $('#editor').returnValue = '';
  $('#editor').onclose = act(async () => {
    if ($('#editor').returnValue === 'save') await api('/api/file', { folder, name, text: $('#editorText').value, overwrite: true });
  });
  $('#editor').showModal();
}
function pick(folder) { uploadFolder = folder; $('#picker').click(); }
$('#picker').onchange = act(async () => {
  try {
    for (const file of $('#picker').files) {
      const form = new FormData();
      form.append('folder', uploadFolder);
      form.append('file', file);
      await api('/api/upload', form);
    }
  } finally { $('#picker').value = ''; await loadTree(); }
});
$('[data-upload]').onclick = () => pick('');
$('[data-new]').onclick = act(() => newFile(''));
$('#newFolder').onclick = act(async () => {
  const name = prompt('Nazwa folderu (projektu):');
  if (name) { await api('/api/folder', { name }); await loadTree(); }
});

/* ---------- terminal ---------- */
let paused = false, table = [], mod = { tx: '', rx: '', bus: '', auto: false };
const clock = ms => new Date(ms).toLocaleTimeString('pl-PL') + '.' + String(ms % 1000).padStart(3, '0');
const isMine = f => f.canId === (f.dir === 'TX' ? mod.tx : mod.rx);

function renderTable() {
  const wanted = $('#filter').value.trim().toUpperCase();
  const order = f => `${isMine(f) ? (f.dir === 'TX' ? 0 : 1) : 2}|${f.canId.padStart(8, '0')}|${f.interface}|${f.dir}`;
  $('#rows').replaceChildren(...table.filter(f => !wanted || f.canId.includes(wanted))
    .sort((a, b) => order(a).localeCompare(order(b)))
    .map(f => {
      const mine = isMine(f);
      const bytes = f.data.map((byte, i) => {
        const at = mine && f.dir === 'RX' ? f.changed[i] : undefined;
        const state = at === undefined ? '' : f.time - at < 500 ? 'moved fresh' : 'moved';
        return el('span', { className: 'byte ' + state, textContent: byte, title: 'B' + i });
      });
      return el('tr', { className: mine ? 'mine ' + f.dir : 'other' },
        ...[f.dir, f.interface, f.canId, f.data.length].map(v => el('td', { textContent: v })),
        el('td', { className: 'data' }, ...bytes),
        ...[f.count, f.period ?? '', clock(f.time)].map(v => el('td', { textContent: v })));
    }));
}
function addErrors(errors) {
  for (const e of errors) $('#errors').append(el('div', { textContent: `${clock(e.time)}  ${e.text}` }));
  while ($('#errors').childElementCount > 3) $('#errors').firstChild.remove();
}
$('#filter').oninput = renderTable;
$('#pause').onclick = () => { paused = !paused; $('#pause').textContent = paused ? 'Wznów' : 'Pauza'; };
$('#reset').onclick = act(async () => { await api('/api/reset', {}); $('#errors').replaceChildren(); });
for (const id of ['#modBus', '#modTx', '#modRx', '#modAuto']) {
  $(id).onchange = act(() => api('/api/module',
    { bus: $('#modBus').value, tx: $('#modTx').value, rx: $('#modRx').value, auto: $('#modAuto').checked }));
}
function setModule(next) {
  const id = $('#send').elements.canId;
  if (!id.value || id.value === mod.tx) id.value = next.tx;
  if (next.bus !== mod.bus) $('#send').elements.interface.value = next.bus;
  mod = next;
  $('#modTx').value = mod.tx;
  $('#modRx').value = mod.rx;
  $('#modBus').value = mod.bus;
  $('#modAuto').checked = mod.auto;
  renderTable();
}
$('#send').onsubmit = act(async e => {
  e.preventDefault();
  const f = e.target.elements;
  await api('/api/send', { interface: f.interface.value, canId: f.canId.value, data: f.data.value,
                           isExtendedId: f.isExtendedId.checked, isFd: f.isFd.checked,
                           bitrateSwitch: f.bitrateSwitch.checked });
});

/* ---------- right column ---------- */
let rules = [];
function renderResults() {
  const cards = rules.map(r => {
    const res = r.result;
    const bytes = `B${r.startByte}${r.length > 1 ? '–B' + (r.startByte + r.length - 1) : ''}`;
    const limits = r.lower === null && r.upper === null ? 'brak limitów'
      : `limity: ${r.lower ?? '−∞'} … ${r.upper ?? '∞'} ${r.unit}`;
    return el('div', { className: 'card ' + (res?.verdict || '') },
      el('div', { className: 'row' },
        el('b', { className: 'name', textContent: r.name, onclick: () => editRule(r) }),
        el('span', { className: 'tag', textContent: res?.verdict || '' }),
        el('button', { textContent: '✕', onclick: act(() => api('/api/rule/delete', { name: r.name })) })),
      el('div', { className: 'value', textContent: res ? `${res.value} ${r.unit}` : '—' }),
      el('div', { className: 'meta', textContent: `ID ${r.canId}${r.match ? ' [' + r.match + ']' : ''} · ${bytes} · ${r.endian} endian${r.signed ? ' · signed' : ''}${r.bitLength ? ` · bity ${r.bitStart}+${r.bitLength}` : ''} · ×${r.scale} +${r.offset}` }),
      el('div', { className: 'meta', textContent: limits }),
      res ? el('div', { className: 'meta', textContent: `raw ${res.raw} · próbek ${res.count} · min ${res.min} · max ${res.max} · NOK ${res.nok}` }) : null,
      r.source ? el('div', { className: 'meta', textContent: 'źródło: ' + r.source }) : null);
  });
  $('#results').replaceChildren(...(cards.length ? cards : [el('div', { className: 'hint',
    textContent: 'Brak przeliczeń. Poproś AI albo dodaj ręcznie.' })]));
  const limited = rules.filter(r => r.lower !== null || r.upper !== null);
  const failed = limited.filter(r => r.result?.nok).length;
  const missing = limited.filter(r => !r.result).length;
  const verdict = $('#verdict');
  verdict.textContent = !limited.length ? '' : failed ? `NEGATYWNY — ${failed} poza limitem (od resetu)`
    : missing ? `Czekam na pomiary: ${missing}` : `OK — ${limited.length} w limitach`;
  verdict.style.color = failed ? 'var(--nok)' : missing ? 'var(--dim)' : 'var(--ok)';
}
let editing = null;
function editRule(rule) {
  const form = $('#ruleForm');
  form.reset();
  editing = rule?.name || null;
  for (const input of form.elements) {
    if (!input.name || !rule) continue;
    if (input.type === 'checkbox') input.checked = rule[input.name];
    else input.value = rule[input.name] ?? '';
  }
  $('#ruleDialog').showModal();
}
$('#addRule').onclick = () => editRule(null);
$('#ruleCancel').onclick = () => $('#ruleDialog').close();
$('#ruleForm').onsubmit = act(async e => {
  e.preventDefault();
  const rule = Object.fromEntries(new FormData(e.target));
  rule.signed = e.target.elements.signed.checked;
  await api('/api/rule', { rule, replaces: editing });
  $('#ruleDialog').close();
});

/* ---------- chat ---------- */
function addMessage(m) {
  const box = el('div', { className: 'msg ' + m.role }, m.text);
  for (const x of m.exchanges || []) {
    box.append(el('div', { className: 'frame tx', textContent: `→ ${x.interface} ${x.canId}  ${x.data}  ${x.label}` }));
    for (const data of x.rx.length ? x.rx : ['(brak odpowiedzi)']) {
      box.append(el('div', { className: 'frame rx', textContent: `← ${x.rxId}  ${data}` }));
    }
  }
  for (const frame of m.frames || []) {
    const text = `${frame.interface} ${frame.canId} ${frame.data}${frame.isExtendedId ? ' EXT' : ''}${frame.isFd ? ' FD' : ''}`;
    const button = el('button', { textContent: 'Wyślij' });
    button.onclick = act(async () => {
      button.disabled = true;
      try { await api('/api/send', frame); button.textContent = 'Wyślij ponownie'; }
      finally { button.disabled = false; }
    });
    box.append(el('div', { className: 'frame' }, button, `${text} — ${frame.label}`));
  }
  const notes = [];
  if (m.rules?.length) notes.push('Ustawione przeliczenia: ' + m.rules.join(', '));
  if (m.rejected?.length) notes.push('Odrzucone: ' + m.rejected.join('; '));
  if (m.files) notes.push('Przeczytane pliki: ' + (m.files.join(', ') || 'żadne'));
  if (m.cut?.length) notes.push('UWAGA, ucięte (za duże): ' + m.cut.join(', '));
  if (notes.length) box.append(el('div', { className: 'meta', textContent: notes.join('\n') }));
  $('#messages').append(box);
  $('#messages').scrollTop = $('#messages').scrollHeight;
  return box;
}
$('#ask').onsubmit = async e => {
  e.preventDefault();
  const input = e.target.elements.message, message = input.value.trim();
  if (!message || input.disabled) return;
  addMessage({ role: 'user', text: message });
  const waiting = addMessage({ role: 'ai', text: 'Analizuję…' });
  input.value = '';
  input.disabled = true;
  try {
    const answer = await api('/api/chat', { message });
    waiting.remove();
    addMessage(answer);
  } catch (error) {
    waiting.textContent = 'Błąd: ' + error.message;
    input.value = message;
  }
  input.disabled = false;
  input.focus();
};
$('#ask textarea').onkeydown = e => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('#ask').requestSubmit(); }
};
$('#clearChat').onclick = act(async () => {
  if (confirm('Wyczyścić rozmowę?')) { await api('/api/chat/clear', {}); $('#messages').replaceChildren(); }
});

/* ---------- live stream ---------- */
const stream = new EventSource('/api/stream');
stream.onopen = () => { $('#errors').replaceChildren(); };
stream.onerror = () => { $('#status').textContent = '● brak połączenia z aplikacją'; };
stream.onmessage = event => {
  const { table: next, errors, state } = JSON.parse(event.data);
  if (next && !paused) { table = next; renderTable(); }
  addErrors(errors);
  if (!state) return;
  $('#status').textContent = state.bridge
    ? '● kontener · ' + Object.entries(state.can).map(([n, up]) => `${n} ${up === null ? '?' : up ? '✓' : '✗'}`).join(' · ') : '● kontener niedostępny';
  rules = state.rules;
  if (JSON.stringify(state.module) !== JSON.stringify(mod)) setModule(state.module);
  renderResults();
  if (JSON.stringify(projects) !== JSON.stringify(state.projects)) {
    projects = state.projects;
    loadTree();
  }
  $('#chips').replaceChildren(...projects.map(p =>
    el('button', { className: 'chip', textContent: `projekt: ${p} ✕`, onclick: act(() => toggle(p)) })));
};
loadTree();
api('/api/chat').then(history => history.forEach(addMessage));
