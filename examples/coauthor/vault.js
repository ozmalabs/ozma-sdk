// SPDX-License-Identifier: MIT
// Encrypted, optimistic-concurrency-protected local draft storage.
(function () {
  "use strict";

  window.draftVault = async function (passphrase, resource, name) {
    if (typeof passphrase !== "string" || typeof resource !== "string" || typeof name !== "string") {
      throw new TypeError("passphrase, resource and name must be strings");
    }
    const encoder = new TextEncoder();
    const storageKey = "ozma-draft-vault:" + JSON.stringify([resource, name]);
    const aad = encoder.encode(JSON.stringify(["ozma-draft-vault-v1", resource, name]));
    const locks = navigator.locks;
    if (!locks || typeof locks.request !== "function") throw new Error("Web Locks are required");

    async function derive(salt) {
      const material = await crypto.subtle.importKey("raw", encoder.encode(passphrase), "PBKDF2", false, ["deriveKey"]);
      return crypto.subtle.deriveKey(
        { name: "PBKDF2", hash: "SHA-256", salt, iterations: 250000 },
        material,
        { name: "AES-GCM", length: 256 },
        false,
        ["encrypt", "decrypt"]
      );
    }

    let observed = localStorage.getItem(storageKey);
    async function load() {
      return locks.request(storageKey, async () => {
        const raw = localStorage.getItem(storageKey);
        if (raw === null) { observed = null; return null; }
        const envelope = JSON.parse(raw);
        if (!envelope || envelope.version !== 1 || typeof envelope.salt !== "string" ||
            typeof envelope.iv !== "string" || typeof envelope.data !== "string") {
          throw new Error("Invalid encrypted draft");
        }
        const decode = value => Uint8Array.from(atob(value), c => c.charCodeAt(0));
        const key = await derive(decode(envelope.salt));
        const plain = await crypto.subtle.decrypt(
          { name: "AES-GCM", iv: decode(envelope.iv), additionalData: aad }, key, decode(envelope.data)
        );
        observed = raw;
        return JSON.parse(new TextDecoder().decode(plain));
      });
    }

    async function save(obj) {
      const plain = encoder.encode(JSON.stringify(obj));
      return locks.request(storageKey, async () => {
        if (localStorage.getItem(storageKey) !== observed) throw new Error("Draft changed since load");
        const salt = crypto.getRandomValues(new Uint8Array(16));
        const iv = crypto.getRandomValues(new Uint8Array(12));
        const key = await derive(salt);
        const data = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: aad }, key, plain);
        const encode = bytes => btoa(Array.from(new Uint8Array(bytes), x => String.fromCharCode(x)).join(''));
        const raw = JSON.stringify({ version: 1, salt: encode(salt), iv: encode(iv), data: encode(data) });
        localStorage.setItem(storageKey, raw);
        observed = raw;
      });
    }

    async function remove() {
      return locks.request(storageKey, () => {
        if (localStorage.getItem(storageKey) !== observed) throw new Error("Draft changed since load");
        localStorage.removeItem(storageKey);
        observed = null;
      });
    }

    return { load, save, remove };
  };
})();
