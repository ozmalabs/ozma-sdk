// SPDX-License-Identifier: MIT
// Same-origin browser identity, persisted as a structured-cloned CryptoKey pair.
const DATABASE = "ozma-coauthor-device";
const STORE = "identity";
const LOCK = "ozma-coauthor-device-identity";
const RECORD = "current";

function requireLock() {
  if (!navigator.locks || typeof navigator.locks.request !== "function") {
    throw new Error("Web Locks are required to manage the browser device identity");
  }
  return navigator.locks;
}

function openDatabase() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DATABASE, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
    request.onblocked = () => reject(new Error("Device identity database upgrade is blocked"));
  });
}

async function withStore(mode, action) {
  const database = await openDatabase();
  try {
    return await new Promise((resolve, reject) => {
      const transaction = database.transaction(STORE, mode);
      const store = transaction.objectStore(STORE);
      let result;
      try { result = action(store); } catch (error) { reject(error); return; }
      transaction.oncomplete = () => resolve(result);
      transaction.onerror = () => reject(transaction.error);
      transaction.onabort = () => reject(transaction.error || new Error("Device identity transaction aborted"));
    });
  } finally {
    database.close();
  }
}

function encode(bytes) {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return btoa(binary);
}

export async function browserDevice() {
  const locks = requireLock();
  return locks.request(LOCK, async () => {
    let record = await withStore("readonly", store => new Promise((resolve, reject) => {
      const request = store.get(RECORD);
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    }));
    if (!record) {
      const keys = await crypto.subtle.generateKey("Ed25519", false, ["sign", "verify"]);
      record = { device: crypto.randomUUID(), keys };
      await withStore("readwrite", store => store.put(record, RECORD));
    }
    const publicKey = encode(new Uint8Array(await crypto.subtle.exportKey("raw", record.keys.publicKey)));
    return {
      device: record.device,
      publicKey,
      sign: async bytes => encode(new Uint8Array(await crypto.subtle.sign("Ed25519", record.keys.privateKey, bytes)))
    };
  });
}

export async function forgetDevice() {
  const locks = requireLock();
  await locks.request(LOCK, () => withStore("readwrite", store => store.delete(RECORD)));
}
