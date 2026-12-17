// SPDX-License-Identifier: MIT
import { command } from './commands.js';
const $ = (id) => document.getElementById(id);
const token = location.hash.slice(1);
let current,
  busy = false,
  voice = false,
  world;
let draftTurn;
const names = { build: 'Pip', review: 'Rue', user: 'You', system: 'Board' };
const auth = { authorization: `Bearer ${token}` };
function render(s) {
  if (current && s.turn <= current.turn) return;
  const changed = s.revision !== current?.revision;
  const previous = current?.turn ?? 0;
  current = s;
  $('source').textContent = (s.fixture ? 'Sample' : 'Portfolio') + ' · local pilot';
  $('advance').hidden = !s.fixture;
  if (changed) {
    $('task').length = 1;
    for (const t of s.tasks) $('task').add(new Option(`${t.label} · ${t.readiness}`, t.id));
  }
  const p = s.point,
    stale = p && (!s.online || p.revision !== s.revision);
  $('task').value = !stale && p ? p.id : '';
  $('detail').textContent = p
    ? `${p.id} @ ${p.revision.slice(0, 8)}${stale ? ' · STALE' : ''}\n${p.summary}`
    : 'Select a task, or click the illuminated board.';
  $('latest').hidden = !stale || !s.online || !s.tasks.some((t) => t.id === p.id);
  $('review').disabled =
    !p || !!stale || s.receipts.some((r) => r.id === p.id && r.revision === p.revision);
  $('review').textContent = s.agent === 'review' ? 'Confirm local review' : 'Hand to Rue';
  $('count').textContent = `${s.receipts.length} local`;
  $('question').placeholder = `Ask ${names[s.agent]}…`;
  for (const [id, a] of [
    ['build', 'build'],
    ['reviewer', 'review'],
  ])
    $(id).setAttribute('aria-pressed', String(s.agent === a));
  const log = $('history'),
    bottom = log.scrollHeight - log.scrollTop - log.clientHeight < 30;
  for (const row of s.history.filter((r) => r.turn > previous)) {
    const el = document.createElement('article'),
      title = document.createElement('b');
    title.textContent = names[row.who];
    el.className = row.who;
    el.append(title, row.text);
    log.append(el);
    if (row.who !== 'user') {
      $('caption').textContent = `${names[row.who]} · ${row.text.slice(0, 150)}`;
      if (voice && previous && row.who !== 'system') {
        const line = new SpeechSynthesisUtterance(row.text);
        line.voice = localVoice();
        if (line.voice) {
          speechSynthesis.cancel();
          speechSynthesis.speak(line);
        }
      }
    }
  }
  while (log.children.length > 64) log.firstChild.remove();
  if (bottom) log.scrollTop = log.scrollHeight;
  world?.update(s);
}
async function sync(cmd) {
  if (cmd && (!current || busy)) return false;
  if (cmd) busy = true;
  try {
    const response = await fetch('/session', {
      method: cmd ? 'POST' : 'GET',
      headers: { ...auth, 'If-None-Match': `"${current?.turn}"` },
      body: cmd ? JSON.stringify({ turn: current.turn, ...cmd }) : undefined,
    });
    if (response.status === 304) return true;
    if (response.status === 403)
      throw Error('Open the private workshop link printed by the server.');
    const s = await response.json();
    if (!response.ok) throw Error(s.error);
    render(s);
    $('notice').textContent = '';
    return true;
  } catch (e) {
    $('notice').textContent = e.message;
    return false;
  } finally {
    if (cmd) busy = false;
  }
}
const point = (id) => sync({ type: 'point', id, revision: current.revision });
const talk = (agent) => sync({ type: 'talk', agent });
const ask = (text) => sync({ type: 'ask', text });
$('task').onchange = (e) => e.target.value && point(e.target.value);
$('latest').onclick = () => point(current.point.id);
$('build').onclick = () => talk('build');
$('reviewer').onclick = () => talk('review');
$('why').onclick = () => ask('What’s blocking it?');
$('status').onclick = () => ask('Status?');
$('advance').onclick = () => sync({ type: 'advance' });
$('review').onclick = () => {
  if (current.agent !== 'review') return talk('review');
  const { id, revision } = current.point;
  if (confirm(`Record a local review for ${id} @ ${revision.slice(0, 8)}?`))
    sync({ type: 'confirm', id, revision, confirm: true });
};
document.querySelector('footer form').onsubmit = async (e) => {
  e.preventDefault();
  const q = $('question');
  const original = q.value;
  if ((await ask(original)) && q.value === original) q.value = '';
};
function terminal(open) {
  $('console').hidden = !open;
  $('caption').hidden = open;
  $('tips').hidden = open;
  world.focus(open);
  $(open ? 'line' : 'game').focus({ preventScroll: true });
}
$('leave').onclick = () => terminal(false);
$('line').onkeydown = (e) => {
  if (e.key === 'Escape') terminal(false);
};
$('line').oninput = (e) => {
  draftTurn = e.target.value ? (draftTurn ?? current.turn) : undefined;
};
$('console').onsubmit = async (e) => {
  e.preventDefault();
  const line = $('line'),
    value = line.value;
  const { quit, output, action } = command(value, current);
  if (action && draftTurn !== undefined && draftTurn !== current.turn) {
    $('notice').textContent =
      'The session changed while you typed. Check the target and re-enter the command.';
    line.select();
    draftTurn = undefined;
    return;
  }
  if (quit) terminal(false);
  else if (output) world.print(output);
  else {
    world.update(current);
    if (!(await sync(action))) return;
  }
  if (line.value === value) {
    line.value = '';
    draftTurn = undefined;
  }
};
function localVoice() {
  return window.speechSynthesis?.getVoices().find((v) => v.localService && v.lang.startsWith('en'));
}
$('voice').onclick = () => {
  if (!voice && !localVoice()) {
    $('notice').textContent = 'No local English speech voice available.';
    return;
  }
  voice = !voice;
  $('voice').setAttribute('aria-pressed', String(voice));
  $('voice').textContent = voice ? 'Voice on' : 'Voice off';
  if (!voice) speechSynthesis.cancel();
};
$('switch').onclick = () => {
  const text = document.body.classList.toggle('text');
  $('switch').textContent = text ? '3D view' : 'Text view';
};
if (await sync()) {
  setInterval(() => sync(), 1000);
  try {
    const { workshop } = await import('/world.js');
    world = workshop(
      $('game'),
      talk,
      () => point(current.tasks.find((t) => t.blockers.length)?.id ?? current.tasks[0].id),
      () => terminal(true),
    );
    world.update(current);
  } catch (e) {
    $('switch').click();
    $('switch').disabled = true;
    $('notice').textContent = '3D unavailable. Continuing in text mode.';
    console.warn(e);
  }
}
