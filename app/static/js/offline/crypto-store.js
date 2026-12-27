/* MWENYU Saúde Digital — Cifragem Local com Web Crypto AES-GCM 256 (CP08)
 * - Chave não-extraível (extractable: false) gerada por utilizador em IndexedDB separado.
 * - Sem chaves fixas no código JavaScript.
 * - Sem armazenamento em Web Storage.
 * - Limite documentado: reduz exposição casual em repouso, mas não substitui defesa contra XSS
 *   nem protege contra acesso físico a dispositivo desbloqueado.
 */

(function (global) {
  "use strict";

  const KEY_DB_NAME = "mwenyu_keystore_v1";
  const KEY_STORE_NAME = "user_keys";

  function openKeyDb() {
    return new Promise(function (resolve, reject) {
      if (!global.indexedDB) {
        reject(new Error("INDEXEDDB_UNAVAILABLE"));
        return;
      }
      const req = global.indexedDB.open(KEY_DB_NAME, 1);
      req.onupgradeneeded = function (event) {
        const db = event.target.result;
        if (!db.objectStoreNames.contains(KEY_STORE_NAME)) {
          db.createObjectStore(KEY_STORE_NAME, { keyPath: "user_scope" });
        }
      };
      req.onsuccess = function () {
        resolve(req.result);
      };
      req.onerror = function () {
        reject(req.error || new Error("KEYSTORE_OPEN_ERROR"));
      };
    });
  }

  function hasWebCrypto() {
    return Boolean(global.crypto && global.crypto.subtle && global.crypto.getRandomValues);
  }

  function getStoredKey(db, userScope) {
    return new Promise(function (resolve, reject) {
      const tx = db.transaction(KEY_STORE_NAME, "readonly");
      const req = tx.objectStore(KEY_STORE_NAME).get(userScope);
      req.onsuccess = function () {
        resolve(req.result ? req.result.key : null);
      };
      req.onerror = function () {
        reject(req.error);
      };
    });
  }

  function putStoredKey(db, userScope, cryptoKey) {
    return new Promise(function (resolve, reject) {
      const tx = db.transaction(KEY_STORE_NAME, "readwrite");
      const req = tx.objectStore(KEY_STORE_NAME).put({
        user_scope: userScope,
        key: cryptoKey,
        created_at: new Date().toISOString(),
      });
      req.onsuccess = function () {
        resolve(cryptoKey);
      };
      req.onerror = function () {
        reject(req.error);
      };
    });
  }

  async function getOrCreateUserKey(userScope) {
    if (!hasWebCrypto()) {
      return null;
    }
    const db = await openKeyDb();
    try {
      const existing = await getStoredKey(db, userScope);
      if (existing) {
        return existing;
      }
      const generated = await global.crypto.subtle.generateKey(
        { name: "AES-GCM", length: 256 },
        false, // não-extraível
        ["encrypt", "decrypt"]
      );
      await putStoredKey(db, userScope, generated);
      return generated;
    } finally {
      db.close();
    }
  }

  function bytesToBase64(bytes) {
    let binary = "";
    for (let i = 0; i < bytes.length; i += 1) {
      binary += String.fromCharCode(bytes[i]);
    }
    return global.btoa(binary);
  }

  function base64ToBytes(b64) {
    const binary = global.atob(b64);
    const out = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      out[i] = binary.charCodeAt(i);
    }
    return out;
  }

  async function encryptPayload(userScope, payloadObj) {
    const jsonStr = JSON.stringify(payloadObj || {});
    if (!hasWebCrypto()) {
      return { alg: "PLAIN_FALLBACK", data: jsonStr };
    }
    const key = await getOrCreateUserKey(userScope);
    if (!key) {
      return { alg: "PLAIN_FALLBACK", data: jsonStr };
    }
    const iv = global.crypto.getRandomValues(new Uint8Array(12));
    const encoded = new TextEncoder().encode(jsonStr);
    const cipherBuffer = await global.crypto.subtle.encrypt(
      { name: "AES-GCM", iv: iv },
      key,
      encoded
    );
    return {
      alg: "AES-GCM-256",
      iv: bytesToBase64(iv),
      ciphertext: bytesToBase64(new Uint8Array(cipherBuffer)),
    };
  }

  async function decryptPayload(userScope, envelope) {
    if (!envelope || typeof envelope !== "object") {
      throw new Error("INVALID_ENVELOPE");
    }
    if (envelope.alg === "PLAIN_FALLBACK") {
      return JSON.parse(envelope.data);
    }
    if (envelope.alg !== "AES-GCM-256" || !hasWebCrypto()) {
      throw new Error("LOCAL_KEY_UNAVAILABLE");
    }
    const db = await openKeyDb();
    let key = null;
    try {
      key = await getStoredKey(db, userScope);
    } finally {
      db.close();
    }
    if (!key) {
      // Nunca descartar silenciosamente: sinalizar erro explícito de chave
      throw new Error("LOCAL_KEY_UNAVAILABLE");
    }
    const iv = base64ToBytes(envelope.iv);
    const cipherBytes = base64ToBytes(envelope.ciphertext);
    const plainBuffer = await global.crypto.subtle.decrypt(
      { name: "AES-GCM", iv: iv },
      key,
      cipherBytes
    );
    return JSON.parse(new TextDecoder().decode(plainBuffer));
  }

  async function destroyUserKey(userScope) {
    const db = await openKeyDb();
    return new Promise(function (resolve, reject) {
      const tx = db.transaction(KEY_STORE_NAME, "readwrite");
      const req = tx.objectStore(KEY_STORE_NAME).delete(userScope);
      req.onsuccess = function () {
        db.close();
        resolve();
      };
      req.onerror = function () {
        db.close();
        reject(req.error);
      };
    });
  }

  global.MwenyuCryptoStore = {
    hasWebCrypto: hasWebCrypto,
    encryptPayload: encryptPayload,
    decryptPayload: decryptPayload,
    destroyUserKey: destroyUserKey,
  };
})(window);
