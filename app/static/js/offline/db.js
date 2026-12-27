/* MWENYU Saúde Digital — Camada IndexedDB Isolada por Utilizador (CP08)
 * Stores:
 * - outbox_operations: fila persistente de operações pendentes
 * - drafts: rascunhos locais permitidos (ex.: rascunho de triagem não avaliado)
 * - sync_metadata: metadados de sincronização por utilizador
 * - sync_conflicts: registo estruturado de conflitos para revisão explícita
 */

(function (global) {
  "use strict";

  const DB_NAME = "mwenyu_offline_v1";
  const DB_VERSION = 1;

  // Campos proibidos em armazenamento local (CT-OFF-18)
  const PROHIBITED_FIELDS = [
    "password",
    "password_hash",
    "csrf_token",
    "session_token",
    "session_id",
    "mwenyu_session",
    "qr_token",
    "raw_token",
    "token_hash",
  ];

  function scrubForbiddenFields(obj) {
    if (!obj || typeof obj !== "object") {
      return obj;
    }
    if (Array.isArray(obj)) {
      return obj.map(scrubForbiddenFields);
    }
    const clean = {};
    Object.keys(obj).forEach(function (key) {
      const lower = key.toLowerCase();
      if (PROHIBITED_FIELDS.indexOf(lower) !== -1) {
        return;
      }
      clean[key] = scrubForbiddenFields(obj[key]);
    });
    return clean;
  }

  function openDb() {
    return new Promise(function (resolve, reject) {
      if (!global.indexedDB) {
        reject(new Error("INDEXEDDB_UNAVAILABLE"));
        return;
      }
      const req = global.indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = function (event) {
        const db = event.target.result;

        if (!db.objectStoreNames.contains("outbox_operations")) {
          const outbox = db.createObjectStore("outbox_operations", { keyPath: "operation_id" });
          outbox.createIndex("by_user_scope", "user_scope", { unique: false });
          outbox.createIndex("by_user_status", ["user_scope", "status"], { unique: false });
          outbox.createIndex("by_idempotency_key", "idempotency_key", { unique: true });
        }

        if (!db.objectStoreNames.contains("drafts")) {
          const drafts = db.createObjectStore("drafts", { keyPath: "draft_id" });
          drafts.createIndex("by_user_scope", "user_scope", { unique: false });
        }

        if (!db.objectStoreNames.contains("sync_metadata")) {
          db.createObjectStore("sync_metadata", { keyPath: "meta_key" });
        }

        if (!db.objectStoreNames.contains("sync_conflicts")) {
          const conflicts = db.createObjectStore("sync_conflicts", { keyPath: "operation_id" });
          conflicts.createIndex("by_user_scope", "user_scope", { unique: false });
        }
      };
      req.onsuccess = function () {
        resolve(req.result);
      };
      req.onerror = function () {
        reject(req.error || new Error("INDEXEDDB_OPEN_FAILED"));
      };
    });
  }

  async function withStore(storeName, mode, callback) {
    const db = await openDb();
    return new Promise(function (resolve, reject) {
      let resultValue;
      const tx = db.transaction(storeName, mode);
      const store = tx.objectStore(storeName);

      tx.oncomplete = function () {
        db.close();
        resolve(resultValue);
      };
      tx.onerror = function () {
        const err = tx.error || new Error("INDEXEDDB_TX_ERROR");
        db.close();
        if (err.name === "QuotaExceededError") {
          reject(new Error("STORAGE_QUOTA_EXCEEDED"));
          return;
        }
        reject(err);
      };
      tx.onabort = function () {
        const err = tx.error || new Error("INDEXEDDB_TX_ABORTED");
        db.close();
        if (err.name === "QuotaExceededError") {
          reject(new Error("STORAGE_QUOTA_EXCEEDED"));
          return;
        }
        reject(err);
      };

      try {
        const reqOrPromise = callback(store);
        if (reqOrPromise && typeof reqOrPromise.onsuccess !== "undefined") {
          reqOrPromise.onsuccess = function () {
            resultValue = reqOrPromise.result;
          };
        } else {
          resultValue = reqOrPromise;
        }
      } catch (err) {
        tx.abort();
        reject(err);
      }
    });
  }

  async function getAllByUserScope(storeName, userScope) {
    return withStore(storeName, "readonly", function (store) {
      return store.index("by_user_scope").getAll(userScope);
    });
  }

  async function getStorageDiagnostics() {
    const info = {
      persisted: false,
      usageBytes: null,
      quotaBytes: null,
      supported: Boolean(global.indexedDB),
    };
    try {
      if (global.navigator && global.navigator.storage) {
        if (typeof global.navigator.storage.persisted === "function") {
          info.persisted = await global.navigator.storage.persisted();
        }
        if (typeof global.navigator.storage.estimate === "function") {
          const est = await global.navigator.storage.estimate();
          info.usageBytes = typeof est.usage === "number" ? est.usage : null;
          info.quotaBytes = typeof est.quota === "number" ? est.quota : null;
        }
      }
    } catch (_err) {
      // diagnóstico opcional
    }
    return info;
  }

  async function requestPersistenceIfSupported() {
    try {
      if (
        global.navigator &&
        global.navigator.storage &&
        typeof global.navigator.storage.persist === "function"
      ) {
        return await global.navigator.storage.persist();
      }
    } catch (_err) {
      return false;
    }
    return false;
  }

  global.MwenyuOfflineDb = {
    DB_NAME: DB_NAME,
    PROHIBITED_FIELDS: PROHIBITED_FIELDS,
    scrubForbiddenFields: scrubForbiddenFields,
    openDb: openDb,
    withStore: withStore,
    getAllByUserScope: getAllByUserScope,
    getStorageDiagnostics: getStorageDiagnostics,
    requestPersistenceIfSupported: requestPersistenceIfSupported,
  };
})(window);
