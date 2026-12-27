/* MWENYU Saúde Digital — Motor de Sincronização Offline (CP08)
 * - Verifica conectividade real via GET /api/v1/sync/ping (não confia cegamente em navigator.onLine)
 * - Protecção multi-aba com Web Locks API (evita envio concorrente da mesma operação)
 * - Backoff exponencial com jitter e limite de tentativas configurável
 * - Suspende sincronização em HTTP 401 (sessão expirada) sem perder a fila local
 * - Respeita Retry-After em HTTP 429
 */

(function (global) {
  "use strict";

  const MAX_RETRY_ATTEMPTS = 5;
  const BASE_BACKOFF_MS = 2000;
  const MAX_BACKOFF_MS = 120000;
  const BATCH_SIZE = 10;

  let localLockHeld = false;
  let stateListeners = [];
  let currentUiState = {
    state: "ONLINE",
    online: true,
    sessionValid: true,
    syncing: false,
    pendingCount: 0,
    syncedCount: 0,
    conflictCount: 0,
    rejectedCount: 0,
    lastSyncedAt: null,
    lastMessage: "",
  };

  function emitState(patch) {
    currentUiState = Object.assign({}, currentUiState, patch || {});
    stateListeners.forEach(function (fn) {
      try {
        fn(currentUiState);
      } catch (_err) {
        // isolar listeners de UI
      }
    });
  }

  function subscribe(listener) {
    stateListeners.push(listener);
    listener(currentUiState);
  }

  function readUserContext() {
    const shell = document.querySelector("[data-mw-user-scope]");
    if (!shell) {
      return { userScope: null, userRole: null, csrfToken: null };
    }
    const csrfInput = document.querySelector('form[action="/auth/logout"] input[name="csrf_token"]') ||
      document.querySelector('input[name="csrf_token"]');
    return {
      userScope: shell.getAttribute("data-mw-user-scope") || null,
      userRole: shell.getAttribute("data-mw-user-role") || null,
      csrfToken: csrfInput ? csrfInput.value : null,
    };
  }

  function computeNextRetryIso(attemptCount, retryAfterSeconds) {
    if (typeof retryAfterSeconds === "number" && retryAfterSeconds > 0) {
      return new Date(Date.now() + retryAfterSeconds * 1000).toISOString();
    }
    const expDelay = Math.min(MAX_BACKOFF_MS, BASE_BACKOFF_MS * Math.pow(2, Math.max(0, attemptCount - 1)));
    const jitter = Math.floor(Math.random() * 1000);
    return new Date(Date.now() + expDelay + jitter).toISOString();
  }

  async function refreshCounts(userScope) {
    if (!userScope) {
      return currentUiState;
    }
    const ops = await global.MwenyuOutbox.listOperations(userScope);
    const pendingCount = ops.filter(function (o) {
      return o.status === "PENDING" || o.status === "RETRYING" || o.status === "SYNCING";
    }).length;
    const syncedCount = ops.filter(function (o) {
      return o.status === "SYNCED";
    }).length;
    const conflictCount = ops.filter(function (o) {
      return o.status === "CONFLICT" || o.status === "NEEDS_REVIEW";
    }).length;
    const rejectedCount = ops.filter(function (o) {
      return o.status === "REJECTED";
    }).length;
    const lastSyncedAt = await global.MwenyuOutbox.getSyncMeta(userScope, "last_synced_at");

    let nextState = currentUiState.online ? "ONLINE" : "OFFLINE";
    if (!currentUiState.sessionValid) {
      nextState = "NEEDS_ATTENTION";
    } else if (currentUiState.syncing) {
      nextState = "SYNCING";
    } else if (conflictCount > 0 || rejectedCount > 0) {
      nextState = "NEEDS_ATTENTION";
    } else if (pendingCount > 0) {
      nextState = currentUiState.online ? "PENDING_SYNC" : "OFFLINE";
    } else if (syncedCount > 0 && currentUiState.online) {
      nextState = "SYNCED";
    }

    emitState({
      state: nextState,
      pendingCount: pendingCount,
      syncedCount: syncedCount,
      conflictCount: conflictCount,
      rejectedCount: rejectedCount,
      lastSyncedAt: lastSyncedAt,
    });
    return currentUiState;
  }

  async function pingServer() {
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      emitState({ online: false, state: "OFFLINE" });
      return { reachable: false, authenticated: false, status: 0 };
    }
    try {
      const resp = await fetch("/api/v1/sync/ping", {
        method: "GET",
        credentials: "same-origin",
        cache: "no-store",
        headers: { Accept: "application/json" },
      });
      if (resp.status === 401) {
        emitState({
          online: true,
          sessionValid: false,
          state: "NEEDS_ATTENTION",
          lastMessage: "A sua sessão expirou. Inicie sessão novamente para retomar a sincronização.",
        });
        return { reachable: true, authenticated: false, status: 401 };
      }
      if (!resp.ok) {
        emitState({ online: false, state: "SYNC_ERROR" });
        return { reachable: false, authenticated: false, status: resp.status };
      }
      const data = await resp.json();
      emitState({ online: true, sessionValid: true });
      return { reachable: true, authenticated: true, status: 200, data: data };
    } catch (_err) {
      emitState({
        online: false,
        state: "OFFLINE",
        lastMessage: "Está sem ligação à Internet. Os rascunhos autorizados serão preservados neste dispositivo.",
      });
      return { reachable: false, authenticated: false, status: 0 };
    }
  }

  async function runWithExclusiveLock(taskFn) {
    if (global.navigator && global.navigator.locks && typeof global.navigator.locks.request === "function") {
      return global.navigator.locks.request("mwenyu-sync-lock", { ifAvailable: true }, async function (lock) {
        if (!lock) {
          return { skipped: true, reason: "LOCKED_BY_OTHER_TAB" };
        }
        return await taskFn();
      });
    }
    if (localLockHeld) {
      return { skipped: true, reason: "LOCKED_LOCAL" };
    }
    localLockHeld = true;
    try {
      return await taskFn();
    } finally {
      localLockHeld = false;
    }
  }

  async function syncNow(triggerSource) {
    const ctx = readUserContext();
    if (!ctx.userScope) {
      emitState({ online: navigator.onLine !== false, state: navigator.onLine === false ? "OFFLINE" : "ONLINE" });
      return { skipped: true, reason: "ANONYMOUS" };
    }

    return runWithExclusiveLock(async function () {
      await global.MwenyuOutbox.recoverInterruptedSyncing(ctx.userScope);
      await refreshCounts(ctx.userScope);

      const ping = await pingServer();
      if (!ping.reachable) {
        await refreshCounts(ctx.userScope);
        return { skipped: true, reason: "OFFLINE" };
      }
      if (!ping.authenticated) {
        await refreshCounts(ctx.userScope);
        return { skipped: true, reason: "SESSION_EXPIRED" };
      }
      if (ping.data && "user:" + ping.data.user_id !== ctx.userScope) {
        emitState({
          sessionValid: false,
          state: "NEEDS_ATTENTION",
          lastMessage: "Conta alterada. Recarregue a página antes de sincronizar.",
        });
        return { skipped: true, reason: "USER_SCOPE_MISMATCH" };
      }

      const batch = await global.MwenyuOutbox.getEligiblePendingBatch(ctx.userScope, BATCH_SIZE);
      if (batch.length === 0) {
        await refreshCounts(ctx.userScope);
        if (triggerSource === "manual") {
          emitState({ lastMessage: "Todas as operações elegíveis foram sincronizadas." });
        }
        return { processed: 0 };
      }

      if (!ctx.csrfToken) {
        emitState({
          state: "NEEDS_ATTENTION",
          lastMessage: "Token de segurança indisponível. Recarregue a página com ligação activa.",
        });
        return { skipped: true, reason: "MISSING_CSRF" };
      }

      emitState({ syncing: true, state: "SYNCING", lastMessage: "A sincronização está em curso." });

      const wireOperations = [];
      const decryptedIds = [];
      for (let i = 0; i < batch.length; i += 1) {
        const op = batch[i];
        try {
          const payload = await global.MwenyuCryptoStore.decryptPayload(ctx.userScope, op.payload_envelope);
          await global.MwenyuOutbox.updateOperation(ctx.userScope, op.operation_id, { status: "SYNCING" });
          wireOperations.push({
            operation_id: op.operation_id,
            idempotency_key: op.idempotency_key,
            operation_type: op.operation_type,
            schema_version: op.schema_version,
            entity_reference: op.entity_reference,
            depends_on: op.depends_on || [],
            created_at_client: op.created_at_client,
            payload: payload,
          });
          decryptedIds.push(op.operation_id);
        } catch (err) {
          await global.MwenyuOutbox.updateOperation(ctx.userScope, op.operation_id, {
            status: "NEEDS_REVIEW",
            last_error_code: err && err.message ? err.message : "LOCAL_DECRYPT_ERROR",
            last_error_message:
              "Não foi possível desencriptar o rascunho local. A operação foi preservada para revisão.",
          });
        }
      }

      if (wireOperations.length === 0) {
        emitState({ syncing: false });
        await refreshCounts(ctx.userScope);
        return { processed: 0 };
      }

      try {
        const resp = await fetch("/api/v1/sync/push", {
          method: "POST",
          credentials: "same-origin",
          cache: "no-store",
          headers: {
            "Content-Type": "application/json",
            Accept: "application/json",
            "X-CSRF-Token": ctx.csrfToken,
          },
          body: JSON.stringify({ operations: wireOperations }),
        });

        if (resp.status === 401) {
          for (let i = 0; i < decryptedIds.length; i += 1) {
            await global.MwenyuOutbox.updateOperation(ctx.userScope, decryptedIds[i], { status: "PENDING" });
          }
          emitState({
            syncing: false,
            sessionValid: false,
            state: "NEEDS_ATTENTION",
            lastMessage: "Sessão expirada durante a sincronização. Inicie sessão novamente.",
          });
          await refreshCounts(ctx.userScope);
          return { processed: 0, reason: "SESSION_EXPIRED" };
        }

        if (resp.status === 429) {
          const retrySec = parseInt(resp.headers.get("Retry-After") || "15", 10);
          const nextIso = computeNextRetryIso(1, isNaN(retrySec) ? 15 : retrySec);
          for (let i = 0; i < decryptedIds.length; i += 1) {
            await global.MwenyuOutbox.updateOperation(ctx.userScope, decryptedIds[i], {
              status: "RETRYING",
              next_retry_at: nextIso,
              last_error_code: "HTTP_429_RATE_LIMITED",
              last_error_message: "Servidor temporariamente ocupado. Nova tentativa agendada.",
            });
          }
          emitState({ syncing: false, state: "SYNC_ERROR", lastMessage: "Limite temporário atingido. A aguardar nova tentativa." });
          await refreshCounts(ctx.userScope);
          return { processed: 0, reason: "RATE_LIMITED" };
        }

        if (!resp.ok) {
          throw new Error("HTTP_" + resp.status);
        }

        const body = await resp.json();
        const serverResults = Array.isArray(body.results) ? body.results : [];
        let anyConflict = false;

        for (let i = 0; i < serverResults.length; i += 1) {
          const res = serverResults[i];
          const opRec = await global.MwenyuOutbox.getOperation(ctx.userScope, res.operation_id);
          if (!opRec) {
            continue;
          }
          await global.MwenyuOutbox.updateOperation(ctx.userScope, res.operation_id, {
            status: res.status,
            last_error_code: res.status === "SYNCED" ? null : res.result_code,
            last_error_message: res.result_message,
            server_entity_id: res.entity_id || null,
            next_retry_at: null,
          });
          if (res.status === "CONFLICT" || res.status === "NEEDS_REVIEW") {
            anyConflict = true;
            await global.MwenyuOutbox.recordConflict(ctx.userScope, opRec, res);
          }
        }

        if (body.synced_count > 0) {
          await global.MwenyuOutbox.setSyncMeta(ctx.userScope, "last_synced_at", body.server_time_utc || new Date().toISOString());
        }

        emitState({
          syncing: false,
          lastMessage: anyConflict
            ? "A sincronização encontrou um conflito. É necessária a sua revisão."
            : "Todas as operações elegíveis foram sincronizadas.",
        });
        await refreshCounts(ctx.userScope);
        return { processed: serverResults.length, body: body };
      } catch (_netErr) {
        for (let i = 0; i < decryptedIds.length; i += 1) {
          const cur = await global.MwenyuOutbox.getOperation(ctx.userScope, decryptedIds[i]);
          const nextAttempt = (cur ? cur.attempt_count : 0) + 1;
          const reachedMax = nextAttempt >= MAX_RETRY_ATTEMPTS;
          await global.MwenyuOutbox.updateOperation(ctx.userScope, decryptedIds[i], {
            status: reachedMax ? "NEEDS_REVIEW" : "RETRYING",
            attempt_count: nextAttempt,
            next_retry_at: reachedMax ? null : computeNextRetryIso(nextAttempt),
            last_error_code: "NETWORK_ERROR",
            last_error_message: reachedMax
              ? "Número máximo de tentativas atingido. Reveja a operação ou sincronize manualmente."
              : "Falha temporária de rede. Nova tentativa agendada automaticamente.",
          });
        }
        emitState({
          syncing: false,
          online: false,
          state: "OFFLINE",
          lastMessage: "Sem resposta do servidor. As operações pendentes permanecem guardadas neste dispositivo.",
        });
        await refreshCounts(ctx.userScope);
        return { processed: 0, reason: "NETWORK_ERROR" };
      }
    });
  }

  function requestBackgroundSyncIfSupported() {
    if ("serviceWorker" in navigator && "SyncManager" in window) {
      navigator.serviceWorker.ready
        .then(function (reg) {
          return reg.sync.register("mwenyu-outbox-sync");
        })
        .catch(function () {
          // Fallback em primeiro plano já está activo
        });
    }
  }

  global.MwenyuSyncEngine = {
    MAX_RETRY_ATTEMPTS: MAX_RETRY_ATTEMPTS,
    subscribe: subscribe,
    readUserContext: readUserContext,
    refreshCounts: refreshCounts,
    pingServer: pingServer,
    syncNow: syncNow,
    requestBackgroundSyncIfSupported: requestBackgroundSyncIfSupported,
    getState: function () {
      return currentUiState;
    },
  };
})(window);
