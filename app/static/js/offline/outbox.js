/* MWENYU Saúde Digital — Fila de Operações Outbox Pattern (CP08)
 * Estados controlados: PENDING, SYNCING, RETRYING, SYNCED, CONFLICT, REJECTED, NEEDS_REVIEW
 * Nunca regride uma operação já SYNCED para PENDING.
 */

(function (global) {
  "use strict";

  const SCHEMA_VERSION = 1;
  const ALLOWED_STATUSES = [
    "PENDING",
    "SYNCING",
    "RETRYING",
    "SYNCED",
    "CONFLICT",
    "REJECTED",
    "NEEDS_REVIEW",
  ];

  function generateUuid() {
    if (global.crypto && typeof global.crypto.randomUUID === "function") {
      return global.crypto.randomUUID();
    }
    const bytes = new Uint8Array(16);
    global.crypto.getRandomValues(bytes);
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = Array.from(bytes, function (b) {
      return b.toString(16).padStart(2, "0");
    }).join("");
    return (
      hex.slice(0, 8) +
      "-" +
      hex.slice(8, 12) +
      "-" +
      hex.slice(12, 16) +
      "-" +
      hex.slice(16, 20) +
      "-" +
      hex.slice(20)
    );
  }

  function requireUserScope(userScope) {
    if (!userScope || typeof userScope !== "string" || !userScope.startsWith("user:")) {
      throw new Error("INVALID_USER_SCOPE");
    }
    return userScope;
  }

  async function enqueueOperation(params) {
    const userScope = requireUserScope(params.userScope);
    const cleanPayload = global.MwenyuOfflineDb.scrubForbiddenFields(params.payload || {});
    const encryptedPayload = await global.MwenyuCryptoStore.encryptPayload(userScope, cleanPayload);

    const opId = params.operationId || "op-" + generateUuid();
    const idempotencyKey = params.idempotencyKey || "idem-" + generateUuid();
    const record = {
      operation_id: opId,
      idempotency_key: idempotencyKey,
      operation_type: String(params.operationType || "").trim().toUpperCase(),
      entity_reference: params.entityReference ? String(params.entityReference) : null,
      payload_envelope: encryptedPayload,
      summary_label: String(params.summaryLabel || params.operationType || "Operação pendente").slice(0, 140),
      schema_version: SCHEMA_VERSION,
      user_scope: userScope,
      created_at_client: new Date().toISOString(),
      status: "PENDING",
      attempt_count: 0,
      next_retry_at: null,
      last_error_code: null,
      last_error_message: null,
      server_entity_id: null,
      depends_on: Array.isArray(params.dependsOn) ? params.dependsOn.slice(0, 10) : [],
    };

    await global.MwenyuOfflineDb.withStore("outbox_operations", "readwrite", function (store) {
      return store.put(record);
    });
    return record;
  }

  async function listOperations(userScope) {
    const scope = requireUserScope(userScope);
    const items = await global.MwenyuOfflineDb.getAllByUserScope("outbox_operations", scope);
    return (items || []).sort(function (a, b) {
      return String(a.created_at_client || "").localeCompare(String(b.created_at_client || ""));
    });
  }

  async function getOperation(userScope, operationId) {
    const scope = requireUserScope(userScope);
    const rec = await global.MwenyuOfflineDb.withStore("outbox_operations", "readonly", function (store) {
      return store.get(operationId);
    });
    if (!rec || rec.user_scope !== scope) {
      return null;
    }
    return rec;
  }

  async function updateOperation(userScope, operationId, patch) {
    const scope = requireUserScope(userScope);
    const current = await getOperation(scope, operationId);
    if (!current) {
      return null;
    }

    // Protecção de estado: nunca regredir SYNCED para PENDING/RETRYING/SYNCING
    if (
      current.status === "SYNCED" &&
      patch.status &&
      patch.status !== "SYNCED"
    ) {
      return current;
    }

    if (patch.status && ALLOWED_STATUSES.indexOf(patch.status) === -1) {
      throw new Error("INVALID_OUTBOX_STATUS");
    }

    const updated = Object.assign({}, current, patch, { user_scope: scope });
    await global.MwenyuOfflineDb.withStore("outbox_operations", "readwrite", function (store) {
      return store.put(updated);
    });
    return updated;
  }

  async function recordConflict(userScope, opRecord, conflictInfo) {
    const scope = requireUserScope(userScope);
    const conflictEntry = {
      operation_id: opRecord.operation_id,
      idempotency_key: opRecord.idempotency_key,
      operation_type: opRecord.operation_type,
      summary_label: opRecord.summary_label,
      user_scope: scope,
      status: conflictInfo.status || "CONFLICT",
      result_code: conflictInfo.result_code || "DOMAIN_CONFLICT",
      result_message: conflictInfo.result_message || "Conflito detectado pelo servidor.",
      conflict_reason: conflictInfo.conflict_reason || null,
      detected_at: new Date().toISOString(),
    };
    await global.MwenyuOfflineDb.withStore("sync_conflicts", "readwrite", function (store) {
      return store.put(conflictEntry);
    });
    return conflictEntry;
  }

  async function listConflicts(userScope) {
    const scope = requireUserScope(userScope);
    return (await global.MwenyuOfflineDb.getAllByUserScope("sync_conflicts", scope)) || [];
  }

  async function removeOperation(userScope, operationId) {
    const scope = requireUserScope(userScope);
    const existing = await getOperation(scope, operationId);
    if (!existing) {
      return false;
    }
    await global.MwenyuOfflineDb.withStore("outbox_operations", "readwrite", function (store) {
      return store.delete(operationId);
    });
    await global.MwenyuOfflineDb.withStore("sync_conflicts", "readwrite", function (store) {
      return store.delete(operationId);
    });
    return true;
  }

  async function clearSyncedOperations(userScope) {
    const scope = requireUserScope(userScope);
    const items = await listOperations(scope);
    const synced = items.filter(function (it) {
      return it.status === "SYNCED";
    });
    for (let i = 0; i < synced.length; i += 1) {
      await removeOperation(scope, synced[i].operation_id);
    }
    return synced.length;
  }

  async function recoverInterruptedSyncing(userScope) {
    const scope = requireUserScope(userScope);
    const items = await listOperations(scope);
    let recovered = 0;
    for (let i = 0; i < items.length; i += 1) {
      if (items[i].status === "SYNCING") {
        await updateOperation(scope, items[i].operation_id, {
          status: "PENDING",
          next_retry_at: null,
        });
        recovered += 1;
      }
    }
    return recovered;
  }

  async function getEligiblePendingBatch(userScope, maxBatchSize) {
    const scope = requireUserScope(userScope);
    const items = await listOperations(scope);
    const nowMs = Date.now();
    const syncedIds = new Set(
      items
        .filter(function (it) {
          return it.status === "SYNCED";
        })
        .map(function (it) {
          return it.operation_id;
        })
    );

    const eligible = [];
    const selectedIds = new Set();

    for (let i = 0; i < items.length; i += 1) {
      if (eligible.length >= (maxBatchSize || 10)) {
        break;
      }
      const item = items[i];
      if (item.status !== "PENDING" && item.status !== "RETRYING") {
        continue;
      }
      if (item.next_retry_at && Date.parse(item.next_retry_at) > nowMs) {
        continue;
      }
      const depsOk = (item.depends_on || []).every(function (depId) {
        return syncedIds.has(depId) || selectedIds.has(depId);
      });
      if (!depsOk) {
        continue;
      }
      eligible.push(item);
      selectedIds.add(item.operation_id);
    }
    return eligible;
  }

  async function saveDraft(userScope, draftKey, draftType, draftPayload, label) {
    const scope = requireUserScope(userScope);
    const clean = global.MwenyuOfflineDb.scrubForbiddenFields(draftPayload || {});
    const envelope = await global.MwenyuCryptoStore.encryptPayload(scope, clean);
    const draftRecord = {
      draft_id: scope + "::" + draftKey,
      draft_key: draftKey,
      draft_type: draftType,
      label: String(label || draftType).slice(0, 120),
      user_scope: scope,
      payload_envelope: envelope,
      provisional_notice:
        "Rascunho local provisório. Não constitui avaliação clínica nem confirmação do servidor.",
      updated_at_client: new Date().toISOString(),
    };
    await global.MwenyuOfflineDb.withStore("drafts", "readwrite", function (store) {
      return store.put(draftRecord);
    });
    return draftRecord;
  }

  async function listDrafts(userScope) {
    const scope = requireUserScope(userScope);
    return (await global.MwenyuOfflineDb.getAllByUserScope("drafts", scope)) || [];
  }

  async function deleteDraft(userScope, draftId) {
    const scope = requireUserScope(userScope);
    const current = await global.MwenyuOfflineDb.withStore("drafts", "readonly", function (store) {
      return store.get(draftId);
    });
    if (!current || current.user_scope !== scope) {
      return false;
    }
    await global.MwenyuOfflineDb.withStore("drafts", "readwrite", function (store) {
      return store.delete(draftId);
    });
    return true;
  }

  async function setSyncMeta(userScope, key, value) {
    const scope = requireUserScope(userScope);
    await global.MwenyuOfflineDb.withStore("sync_metadata", "readwrite", function (store) {
      return store.put({
        meta_key: scope + "::" + key,
        user_scope: scope,
        key: key,
        value: value,
        updated_at: new Date().toISOString(),
      });
    });
  }

  async function getSyncMeta(userScope, key) {
    const scope = requireUserScope(userScope);
    const row = await global.MwenyuOfflineDb.withStore("sync_metadata", "readonly", function (store) {
      return store.get(scope + "::" + key);
    });
    return row ? row.value : null;
  }

  global.MwenyuOutbox = {
    SCHEMA_VERSION: SCHEMA_VERSION,
    ALLOWED_STATUSES: ALLOWED_STATUSES,
    enqueueOperation: enqueueOperation,
    listOperations: listOperations,
    getOperation: getOperation,
    updateOperation: updateOperation,
    recordConflict: recordConflict,
    listConflicts: listConflicts,
    removeOperation: removeOperation,
    clearSyncedOperations: clearSyncedOperations,
    recoverInterruptedSyncing: recoverInterruptedSyncing,
    getEligiblePendingBatch: getEligiblePendingBatch,
    saveDraft: saveDraft,
    listDrafts: listDrafts,
    deleteDraft: deleteDraft,
    setSyncMeta: setSyncMeta,
    getSyncMeta: getSyncMeta,
  };
})(window);
