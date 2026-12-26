(() => {
  "use strict";
  const DB = "ozma-offline-v1";
  const STORE = "workspace";
  const key = (principal, appId) => [String(principal), String(appId)];
  function openDb() {
    return new Promise((resolve, reject) => {
      const req = indexedDB.open(DB, 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(STORE))
          db.createObjectStore(STORE, { keyPath: ["principal", "appId"] });
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }
  async function transaction(mode, operation) {
    const db = await openDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, mode),
        store = tx.objectStore(STORE);
      let result;
      try {
        result = operation(store);
      } catch (e) {
        db.close();
        reject(e);
        return;
      }
      tx.oncomplete = () => {
        db.close();
        resolve(result && result.result);
      };
      tx.onerror = tx.onabort = () => {
        db.close();
        reject(tx.error || new Error("IndexedDB transaction failed"));
      };
    });
  }
  const currentKey = async (plan) => {
    if (!plan || !plan.principal || !plan.app || !plan.app.id)
      throw new Error("Workspace identity unavailable");
    return key(plan.principal, plan.app.id);
  };
  async function remember(plan, version, value) {
    const [principal, appId] = await currentKey(plan);
    return transaction("readwrite", (store) => {
      const req = store.get([principal, appId]);
      req.onsuccess = () => {
        const old = req.result;
        if (old && old.dirty) return;
        store.put({
          principal,
          appId,
          version,
          value,
          plan,
          revision: plan.revision,
          dirty: false,
        });
      };
    });
  }
  async function draft(plan, version, value) {
    const [principal, appId] = await currentKey(plan);
    return transaction("readwrite", (store) => {
      const req = store.get([principal, appId]);
      req.onsuccess = () => {
        const old = req.result;
        if (
          old &&
          (old.version !== version || old.revision !== plan.revision)
        ) {
          store.transaction.abort();
          return;
        }
        store.put({
          principal,
          appId,
          version,
          value,
          plan,
          revision: plan.revision,
          dirty: true,
          generation: crypto.randomUUID(),
        });
      };
    });
  }
  async function restore(principal, appId) {
    const row = await transaction("readonly", (store) =>
      store.get(key(principal, appId)),
    );
    return row
      ? {
          plan: row.plan,
          version: row.version,
          value: row.value,
          dirty: !!row.dirty,
        }
      : null;
  }
  async function sync(plan) {
    const [principal, appId] = await currentKey(plan);
    if (!navigator.onLine) return false;
    const row = await transaction("readonly", (store) =>
      store.get([principal, appId]),
    );
    if (!row || !row.dirty) return false;
    try {
      const url = new URL("/plan", location.origin);
      url.searchParams.set("app", appId);
      const response = await fetch(url, {
        credentials: "same-origin",
        cache: "no-store",
      });
      if (!response.ok) return false;
      const fresh = await response.json();
      if (
        fresh.principal !== principal ||
        fresh.app?.id !== appId ||
        fresh.revision !== row.revision
      )
        return false;
      const put = await fetch(`/state/${encodeURIComponent(appId)}`, {
        method: "PUT",
        credentials: "same-origin",
        headers: { "X-Ozma-Action": "1", "Content-Type": "application/json" },
        body: JSON.stringify({
          value: row.value,
          version: row.version,
          principal,
          revision: row.revision,
        }),
      });
      if (!put.ok) return false;
      const saved = await put.json();
      return transaction("readwrite", (store) => {
        const req = store.get([principal, appId]);
        req.onsuccess = () => {
          const latest = req.result;
          if (latest?.dirty && latest.generation === row.generation)
            store.put({ ...latest, version: saved.version, dirty: false });
          else store.transaction.abort();
        };
      }).then(() => true);
    } catch (_) {
      return false;
    }
  }
  async function clear(plan) {
    const id = await currentKey(plan);
    return transaction("readwrite", (store) => store.delete(id));
  }
  // Office collections use a separate key namespace. Every mutation compares
  // the generation seen by this tab inside the same IndexedDB transaction.
  const pointer = "ozma-office-last";
  // Collection keys always have a string principal. Keep the recovery
  // pointer in the same transaction as the collection it identifies.
  const pointerKey = [0, pointer];
  function collection(plan) {
    // Linked readings belong to other grants. Never persist them in this collection.
    const { readings, ...localPlan } = plan;
    const id = key(plan.principal, "office:" + plan.app.id);
    const writer = (navigator.locks ? "locked:" : "") + crypto.randomUUID();
    const sendLock = (sender, fn) =>
      navigator.locks.request("ozma-office-send:" + sender, { ifAvailable: true },
        (lock) => lock ? fn() : false);
    let generation = null,
      tail = Promise.resolve();
    const read = () => transaction("readonly", (store) => store.get(id));
    function matches(row) {
      const saved = row?.plan;
      return !!saved && saved.principal === plan.principal && saved.app?.id === plan.app.id &&
        saved.app.kind === plan.app.kind &&
        saved.app.application?.revision === plan.app.application?.revision &&
        saved.pin === plan.pin && saved.revision === plan.revision &&
        saved.workspace?.id === plan.workspace?.id &&
        saved.workspace?.selected === plan.workspace?.selected;
    }
    function minimumVersion(row) {
      const observed = row.observedVersion ?? row.version;
      if (!Number.isSafeInteger(row.version) || row.version < 0 ||
          !Number.isSafeInteger(observed) || observed < row.version)
        throw new Error("Invalid device version");
      return observed;
    }
    // An observation is not a write receipt. It can only raise the lower
    // bound on owner reads; it must never rebase the draft or move the pointer.
    function beginRead() {
      const ticket = crypto.randomUUID();
      const run = tail.then(() => transaction("readwrite", (store) => {
        const get = store.get(id);
        get.onsuccess = () => {
          const row = get.result;
          if (!matches(row) || row.generation !== generation || row.pendingRead) {
            store.transaction.abort();
            return;
          }
          store.put({ ...row, pendingRead: ticket });
        };
      })).then(() => ticket);
      tail = run.catch(() => {});
      return run;
    }
    function observe(version, conflict = false, ticket = null) {
      let superseded = false;
      const run = tail.then(() => transaction("readwrite", (store) => {
        const get = store.get(id);
        get.onsuccess = () => {
          const row = get.result;
          if (!matches(row) || (ticket ? row.pendingRead !== ticket : row.generation !== generation)) {
            store.transaction.abort();
            return;
          }
          if (ticket) {
            superseded = row.generation !== generation ||
              (Number.isSafeInteger(version) && version < minimumVersion(row));
            const updated = { ...row };
            delete updated.pendingRead;
            if (Number.isSafeInteger(version) && version > minimumVersion(row)) {
              updated.observedVersion = version;
              if (row.dirty && version > row.version) updated.conflict = true;
            }
            store.put(updated);
            return;
          }
          if (!Number.isSafeInteger(version) || version < minimumVersion(row)) {
            store.transaction.abort();
            return;
          }
          if (version > minimumVersion(row) || (conflict && !row.conflict))
            store.put({ ...row, observedVersion: version, conflict: row.conflict || conflict });
        };
      })).then(() => {
        if (superseded) throw new Error("Device copy changed during read");
      });
      tail = run.catch(() => {});
      return run;
    }
    // A dead tab cannot finish its reservation. Release only the local
    // exclusion, never an unknown observation or the owner's version check.
    async function recoverSender(snapshot) {
      if (!navigator.locks || !snapshot.sending?.startsWith("locked:")) return false;
      return sendLock(snapshot.sending, async () => {
        const token = crypto.randomUUID();
        let recovered;
        await transaction("readwrite", (store) => {
          const get = store.get(id);
          get.onsuccess = () => {
            const row = get.result;
            if (!matches(row) || row.generation !== snapshot.generation ||
                row.generation !== generation || row.sending !== snapshot.sending) {
              store.transaction.abort();
              return;
            }
            recovered = { ...row, generation: token };
            delete recovered.sending;
            store.put(recovered);
          };
        });
        generation = token;
        return recovered;
      });
    }
    function update(next, current, phase) {
      const run = tail.then(async () => {
        const token = next ? crypto.randomUUID() : null;
        await transaction("readwrite", (store) => {
          const get = store.get(id);
          get.onsuccess = () => {
            if (
              (get.result?.generation ?? null) !== generation ||
              (get.result && !matches(get.result)) ||
              (get.result?.sending && get.result.sending !== writer &&
                !(phase === "readback" && next?.value === get.result.value && next.version > get.result.version)) ||
              (get.result?.pendingRead && next && (!next.dirty || phase === "send")) ||
              (current && !current())
            ) {
              store.transaction.abort();
              return;
            }
            if (!next) {
              store.delete(id);
              const last = store.get(pointerKey);
              last.onsuccess = () => {
                const current = last.result?.id;
                // A tombstone prevents fallback to a stale legacy pointer.
                if (current?.[0] === id[0] && current[1] === id[1])
                  store.put({ principal: 0, appId: pointer, id: null });
              };
            } else {
              const row = get.result;
              const floor = matches(row) ? minimumVersion(row) : 0;
              if (((!next.dirty || phase === "send") && next.version < floor) ||
                  (phase === "send" && row?.conflict)) {
                store.transaction.abort();
                return;
              }
              store.put({ principal: 0, appId: pointer, id });
              store.put({
                ...next,
                conflict: !!next.conflict || !!(next.dirty && next.version < floor),
                ...(row?.pendingRead ? { pendingRead: row.pendingRead } : {}),
                ...(phase === "send" || (row?.sending && !phase) ? { sending: writer } : {}),
                observedVersion: Math.max(next.version, floor),
                plan: localPlan,
                principal: id[0],
                appId: id[1],
                generation: token,
              });
            }
          };
        });
        generation = token;
        // Compatibility for older shells only. Quota or policy failure here
        // must not turn a committed IndexedDB update into a reported failure.
        try {
          if (next) localStorage.setItem(pointer, JSON.stringify(id));
          else if (localStorage.getItem(pointer) === JSON.stringify(id))
            localStorage.removeItem(pointer);
        } catch {}
      });
      tail = run.catch(() => {});
      return run;
    }
    return {
      matches,
      minimumVersion,
      recoverSender,
      withSender: (fn) => navigator.locks ? sendLock(writer, fn) : fn(),
      beginRead,
      observe,
      async open() {
        const row = await read();
        generation = row?.generation ?? null;
        return row;
      },
      async enable(version, value, dirty) {
        await navigator.serviceWorker.register("/sw.js");
        await navigator.serviceWorker.ready;
        await update({ version, value, dirty });
      },
      write: (version, value, dirty, conflict, current, phase) =>
        update({ version, value, dirty, conflict }, current, phase),
      remove: () => update(null),
    };
  }
  async function lastCollection() {
    const last = await transaction("readonly", (store) => store.get(pointerKey));
    const id = last ? last.id : JSON.parse(localStorage.getItem(pointer));
    if (!Array.isArray(id) || !id[1]?.startsWith("office:")) return null;
    const row = await transaction("readonly", (store) => store.get(id));
    return row?.plan;
  }
  window.ozmaOffline = Object.freeze({
    remember,
    draft,
    restore,
    sync,
    clear,
    collection,
    lastCollection,
  });
})();
