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
  async function clear() {
    return transaction("readwrite", (store) => store.clear());
  }
  window.ozmaOffline = Object.freeze({ remember, draft, restore, sync, clear });
})();
