// SPDX-License-Identifier: MIT
window.offlineEditor = function (host, request, render) {
  'use strict';
  function add(tag, id, label) {
    const node = document.createElement(tag);
    node.id = id;
    node.textContent = label;
    node.setAttribute('aria-label', label);
    host.append(node);
    return node;
  }
  const password = add('input', 'draftPass', 'Draft passphrase');
  password.type = 'password';
  password.placeholder = 'Draft passphrase (12+ characters)';
  const unlock = add('button', 'unlockDraft', 'Unlock or create vault');
  const text = add('textarea', 'offlineText', 'Offline draft');
  const start = add('button', 'offlineStart', 'Start draft from accepted text');
  const send = add('button', 'offlineSend', 'Submit tracked proposal');
  const discard = add('button', 'offlineDiscard', 'Discard draft');
  const status = add('p', 'offlineStatus', 'Unlock to edit');
  const legacy = add('p','legacyNotice','');
  const clearLegacy=add('button','clearLegacy','Remove old plaintext draft');
  clearLegacy.hidden=true;
  clearLegacy.onclick=()=>{
    if (confirm('Permanently delete the earlier unencrypted draft?')) {
      localStorage.removeItem('ozma-offline:'+JSON.stringify([state.resource_id,name]));
      legacy.textContent=''; clearLegacy.hidden=true;
    }
  };
  status.setAttribute('role', 'status');
  let state, name, vault, draft, timer, busy = false, dirty = false, generation = 0;
  function controls() {
    password.hidden = unlock.hidden = !!vault;
    unlock.disabled = busy;
    start.disabled = busy || !vault || !!draft || !state?.people || state.text === undefined;
    text.readOnly = busy || !draft || draft.sent;
    send.disabled = busy || !draft || draft.sent || state?.text === undefined;
    discard.disabled = busy || !draft;
  }
  async function action(fn) {
    if (busy) return;
    clearTimeout(timer);
    busy = true;
    controls();
    try { await fn(); }
    catch (error) { status.textContent = `Operation failed. ${error.message} Copy unsaved text before leaving.`; }
    finally { busy = false; controls(); }
  }
  unlock.onclick = () => action(async () => {
    if (password.value.length < 12) throw new Error('Use at least 12 characters.');
    const candidate = await draftVault(password.value, state.resource_id, name);
    password.value = '';
    draft = await candidate.load();
    vault = candidate;
    text.value = draft?.content ?? '';
    status.textContent = draft ? (draft.sent ? 'Proposal submitted.' : 'Draft restored.') : 'Vault unlocked.';
  });
  async function save() {
    const version = generation;
    await vault.save({...draft});
    if (version === generation) {
      dirty = false;
      status.textContent = 'Draft saved locally.';
    }
  }
  start.onclick = () => action(async () => {
    draft = {base:state.text, revision:state.revision, content:state.text, id:crypto.randomUUID(), sent:false};
    text.value = draft.content;
    dirty = true;
    await save();
    try { localStorage.setItem('ozma-last:'+name, state.resource_id); }
    catch { status.textContent = 'Draft saved. Offline lookup unavailable.'; }
  });
  text.oninput = () => {
    draft.content = text.value;
    draft.id = crypto.randomUUID();
    generation++;
    dirty = true;
    status.textContent = 'Saving…';
    clearTimeout(timer);
    timer = setTimeout(() => save().catch(() => {
      status.textContent = 'Save failed. Copy your draft before leaving.';
    }), 250);
  };
  discard.onclick = () => action(async () => {
    await vault.remove();
    generation++;
    dirty = false;
    draft = null;
    text.value = '';
    status.textContent = 'Draft discarded.';
  });
  send.onclick = () => action(async () => {
    await save();
    const original = [...draft.base], replacement = [...draft.content];
    if (draft.base === draft.content) throw new Error('No changes.');
    let prefix = 0, suffix = 0;
    while (prefix < original.length && original[prefix] === replacement[prefix]) prefix++;
    while (suffix < Math.min(original.length, replacement.length) - prefix &&
      original.at(-suffix-1) === replacement.at(-suffix-1)) suffix++;
    const result = await request('/submit', {branch:{
      id:draft.id, base:draft.base, revision:draft.revision, resource_id:state.resource_id,
      edits:[{start:prefix, end:original.length-suffix, after:replacement.slice(prefix,replacement.length-suffix).join('')}]
    }});
    render(result);
    draft.sent = true;
    try { await save(); status.textContent = 'Proposal submitted.'; }
    catch { status.textContent = 'Proposal submitted. Local receipt could not be saved.'; }
  });
  window.addEventListener('beforeunload', e => {
    if (dirty || busy) { e.preventDefault(); e.returnValue = true; }
  });
  controls();
  return {
    update(next) {
      const actor = next.people.find(p => p.me)?.name;
      if (state && (state.resource_id !== next.resource_id || name !== actor)) {
        status.textContent = 'Different document or participant. Reload to switch.';
        busy = true; controls(); return;
      }
      if (!state) {
        try {
          if (localStorage.getItem('ozma-offline:'+JSON.stringify([next.resource_id,actor]))!==null) {
            legacy.textContent='An old unencrypted draft remains in this browser. Back it up before removal. It is not imported automatically.';
            clearLegacy.hidden=false;
          }
        } catch { legacy.textContent='Local storage unavailable.'; }
      }
      name = actor; state = next; controls();
    },
    canLeave: () => !busy && !dirty,
    leave() { clearTimeout(timer); vault = draft = state = null; text.value = password.value = ''; }
  };
};
