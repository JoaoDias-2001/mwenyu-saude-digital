/* MWENYU Saúde Digital — Interface de Estado Offline e Gestão da Fila (CP08)
 * Renderização estritamente segura contra XSS (apenas textContent / createElement).
 */

(function (global) {
  "use strict";

  const BADGE_CONFIG = {
    ONLINE: { text: "Online", cls: "mw-badge mw-badge-success" },
    OFFLINE: { text: "Offline", cls: "mw-badge mw-badge-offline" },
    PENDING_SYNC: { text: "Pendente", cls: "mw-badge mw-badge-warning" },
    SYNCING: { text: "A sincronizar...", cls: "mw-badge mw-badge-primary" },
    SYNCED: { text: "Sincronizado", cls: "mw-badge mw-badge-success" },
    SYNC_ERROR: { text: "Erro de sincronização", cls: "mw-badge mw-badge-danger" },
    NEEDS_ATTENTION: { text: "Requer atenção", cls: "mw-badge mw-badge-danger" },
  };

  function el(tag, className, textContent) {
    const node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (typeof textContent === "string") {
      node.textContent = textContent;
    }
    return node;
  }

  function clearChildren(node) {
    while (node && node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function updateGlobalBadge(uiState) {
    const badge = document.getElementById("mw-net-badge");
    if (!badge) {
      return;
    }
    const cfg = BADGE_CONFIG[uiState.state] || BADGE_CONFIG.ONLINE;
    badge.className = cfg.cls;
    if (uiState.pendingCount > 0 && uiState.state !== "SYNCING") {
      badge.textContent = cfg.text + " (" + uiState.pendingCount + ")";
    } else if (uiState.conflictCount > 0) {
      badge.textContent = cfg.text + " (" + uiState.conflictCount + " conflito)";
    } else {
      badge.textContent = cfg.text;
    }
  }

  function formatLocalTime(isoStr) {
    if (!isoStr) {
      return "Ainda não confirmada";
    }
    try {
      const d = new Date(isoStr);
      return d.toLocaleString("pt-PT");
    } catch (_err) {
      return isoStr;
    }
  }

  async function renderOfflineCenter() {
    const root = document.getElementById("mw-offline-center-root");
    if (!root || !global.MwenyuSyncEngine || !global.MwenyuOutbox) {
      return;
    }

    const ctx = global.MwenyuSyncEngine.readUserContext();
    const uiState = global.MwenyuSyncEngine.getState();

    const statusTextEl = document.getElementById("mw-sync-status-summary");
    const pendingEl = document.getElementById("mw-sync-count-pending");
    const syncedEl = document.getElementById("mw-sync-count-synced");
    const conflictEl = document.getElementById("mw-sync-count-conflict");
    const lastSyncEl = document.getElementById("mw-sync-last-time");
    const storageEl = document.getElementById("mw-storage-diagnostics");
    const outboxListEl = document.getElementById("mw-outbox-list");
    const draftsListEl = document.getElementById("mw-drafts-list");

    if (statusTextEl) {
      if (uiState.lastMessage) {
        statusTextEl.textContent = uiState.lastMessage;
      } else if (uiState.state === "OFFLINE") {
        statusTextEl.textContent =
          "Está sem ligação à Internet. Os rascunhos autorizados serão preservados neste dispositivo.";
      } else if (uiState.pendingCount > 0) {
        statusTextEl.textContent =
          "Existem " + uiState.pendingCount + " operação(ões) à espera de sincronização.";
      } else {
        statusTextEl.textContent = "Ligação activa. Nenhuma operação pendente neste dispositivo.";
      }
    }

    if (pendingEl) pendingEl.textContent = String(uiState.pendingCount);
    if (syncedEl) syncedEl.textContent = String(uiState.syncedCount);
    if (conflictEl) conflictEl.textContent = String(uiState.conflictCount + uiState.rejectedCount);
    if (lastSyncEl) lastSyncEl.textContent = formatLocalTime(uiState.lastSyncedAt);

    if (storageEl) {
      const diag = await global.MwenyuOfflineDb.getStorageDiagnostics();
      const usageKb = diag.usageBytes !== null ? Math.round(diag.usageBytes / 1024) + " KB" : "Indisponível";
      storageEl.textContent =
        "IndexedDB: " +
        (diag.supported ? "Disponível" : "Indisponível") +
        " | Persistência solicitada: " +
        (diag.persisted ? "Activa" : "Gerida pelo navegador") +
        " | Espaço usado: " +
        usageKb +
        " | Cifragem local Web Crypto: " +
        (global.MwenyuCryptoStore.hasWebCrypto() ? "AES-GCM 256 activa" : "Fallback");
    }

    if (!ctx.userScope || !outboxListEl) {
      return;
    }

    const ops = await global.MwenyuOutbox.listOperations(ctx.userScope);
    clearChildren(outboxListEl);

    if (ops.length === 0) {
      outboxListEl.appendChild(
        el("p", "small mw-text-secondary mb-0", "Nenhuma operação na fila local para a conta actual.")
      );
    } else {
      const table = el("table", "table mw-table");
      const thead = el("thead");
      const headRow = el("tr");
      ["Operação", "Estado", "Detalhe / Mensagem", "Acções"].forEach(function (col) {
        const th = el("th", null, col);
        th.setAttribute("scope", "col");
        headRow.appendChild(th);
      });
      thead.appendChild(headRow);
      table.appendChild(thead);

      const tbody = el("tbody");
      ops.forEach(function (op) {
        const tr = el("tr");

        const tdOp = el("td");
        tdOp.appendChild(el("div", "fw-semibold", op.summary_label || op.operation_type));
        tdOp.appendChild(el("div", "small mw-text-secondary", op.operation_type + " • " + op.operation_id));
        tr.appendChild(tdOp);

        const tdStatus = el("td");
        const statusCls =
          op.status === "SYNCED"
            ? "mw-badge mw-badge-success"
            : op.status === "CONFLICT" || op.status === "REJECTED" || op.status === "NEEDS_REVIEW"
            ? "mw-badge mw-badge-danger"
            : "mw-badge mw-badge-warning";
        tdStatus.appendChild(el("span", statusCls, op.status));
        tr.appendChild(tdStatus);

        const tdMsg = el("td");
        tdMsg.appendChild(
          el(
            "div",
            "small",
            op.last_error_message ||
              (op.status === "SYNCED"
                ? "Confirmada pelo servidor."
                : "Pendente — ainda não confirmada pelo servidor.")
          )
        );
        tr.appendChild(tdMsg);

        const tdAct = el("td");
        const wrap = el("div", "d-flex flex-wrap gap-1");
        if (op.status === "RETRYING" || op.status === "NEEDS_REVIEW") {
          const retryBtn = el("button", "btn btn-outline-primary btn-sm", "Tentar novamente");
          retryBtn.type = "button";
          retryBtn.addEventListener("click", async function () {
            await global.MwenyuOutbox.updateOperation(ctx.userScope, op.operation_id, {
              status: "PENDING",
              next_retry_at: null,
              attempt_count: 0,
            });
            await global.MwenyuSyncEngine.syncNow("manual");
            renderOfflineCenter();
          });
          wrap.appendChild(retryBtn);
        }
        if (op.status !== "SYNCING") {
          const delBtn = el("button", "btn btn-outline-danger btn-sm", "Remover");
          delBtn.type = "button";
          delBtn.addEventListener("click", async function () {
            await global.MwenyuOutbox.removeOperation(ctx.userScope, op.operation_id);
            await global.MwenyuSyncEngine.refreshCounts(ctx.userScope);
            renderOfflineCenter();
          });
          wrap.appendChild(delBtn);
        }
        tdAct.appendChild(wrap);
        tr.appendChild(tdAct);
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
      outboxListEl.appendChild(table);
    }

    if (draftsListEl) {
      const drafts = await global.MwenyuOutbox.listDrafts(ctx.userScope);
      clearChildren(draftsListEl);
      if (drafts.length === 0) {
        draftsListEl.appendChild(
          el("p", "small mw-text-secondary mb-0", "Sem rascunhos locais guardados para esta conta.")
        );
      } else {
        drafts.forEach(function (dr) {
          const box = el("div", "p-2 border rounded mb-2 d-flex flex-wrap justify-content-between align-items-center gap-2");
          const info = el("div");
          info.appendChild(el("div", "fw-semibold", dr.label));
          info.appendChild(el("div", "small mw-text-secondary", dr.provisional_notice));
          box.appendChild(info);

          const delBtn = el("button", "btn btn-outline-danger btn-sm", "Eliminar rascunho");
          delBtn.type = "button";
          delBtn.addEventListener("click", async function () {
            await global.MwenyuOutbox.deleteDraft(ctx.userScope, dr.draft_id);
            renderOfflineCenter();
          });
          box.appendChild(delBtn);
          draftsListEl.appendChild(box);
        });
      }
    }
  }

  function bindOfflineCenterControls() {
    const syncBtn = document.getElementById("mw-sync-now-btn");
    if (syncBtn) {
      syncBtn.addEventListener("click", async function () {
        await global.MwenyuSyncEngine.syncNow("manual");
        renderOfflineCenter();
      });
    }

    const clearSyncedBtn = document.getElementById("mw-clear-synced-btn");
    if (clearSyncedBtn) {
      clearSyncedBtn.addEventListener("click", async function () {
        const ctx = global.MwenyuSyncEngine.readUserContext();
        if (!ctx.userScope) return;
        await global.MwenyuOutbox.clearSyncedOperations(ctx.userScope);
        await global.MwenyuSyncEngine.refreshCounts(ctx.userScope);
        renderOfflineCenter();
      });
    }

    const draftForm = document.getElementById("mw-triage-draft-form");
    const feedbackEl = document.getElementById("mw-draft-feedback");
    if (draftForm) {
      draftForm.addEventListener("submit", async function (evt) {
        evt.preventDefault();
        const ctx = global.MwenyuSyncEngine.readUserContext();
        if (!ctx.userScope) return;
        const complaint = (document.getElementById("draft_complaint") || {}).value || "";
        const notes = (document.getElementById("draft_notes") || {}).value || "";
        try {
          await global.MwenyuOutbox.saveDraft(
            ctx.userScope,
            "triage-draft-" + Date.now(),
            "TRIAGE_DRAFT",
            { chief_complaint: complaint, notes: notes },
            "Rascunho de Triagem: " + complaint
          );
          draftForm.reset();
          if (feedbackEl) {
            feedbackEl.textContent =
              "Rascunho guardado localmente com cifragem AES-GCM. Nenhum resultado clínico foi gerado offline; submeta na Triagem quando estiver online.";
            feedbackEl.hidden = false;
          }
          renderOfflineCenter();
        } catch (err) {
          if (feedbackEl) {
            feedbackEl.textContent =
              err && err.message === "STORAGE_QUOTA_EXCEEDED"
                ? "Armazenamento local insuficiente no dispositivo. Elimine rascunhos antigos."
                : "Não foi possível guardar o rascunho localmente.";
            feedbackEl.hidden = false;
          }
        }
      });
    }
  }

  function init() {
    if (!global.MwenyuSyncEngine) {
      return;
    }
    global.MwenyuSyncEngine.subscribe(function (state) {
      updateGlobalBadge(state);
      renderOfflineCenter();
    });
    bindOfflineCenterControls();
  }

  global.MwenyuSyncUi = {
    init: init,
    renderOfflineCenter: renderOfflineCenter,
    updateGlobalBadge: updateGlobalBadge,
  };
})(window);
