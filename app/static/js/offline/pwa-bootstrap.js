/* MWENYU Saúde Digital — Bootstrap PWA & Sincronização (CP08) */

(function (global) {
  "use strict";

  function showUpdateBanner(waitingWorker) {
    const banner = document.getElementById("mw-sw-update-banner");
    const applyBtn = document.getElementById("mw-sw-update-apply");
    if (!banner || !applyBtn) {
      return;
    }
    banner.hidden = false;
    applyBtn.addEventListener(
      "click",
      function () {
        if (global.MwenyuSyncEngine && global.MwenyuSyncEngine.getState().syncing) {
          return;
        }
        waitingWorker.postMessage({ type: "SKIP_WAITING" });
      },
      { once: true }
    );
  }

  function registerServiceWorker() {
    if (!("serviceWorker" in navigator)) {
      return;
    }
    navigator.serviceWorker
      .register("/sw.js", { scope: "/" })
      .then(function (registration) {
        if (registration.waiting) {
          showUpdateBanner(registration.waiting);
        }
        registration.addEventListener("updatefound", function () {
          const installing = registration.installing;
          if (!installing) return;
          installing.addEventListener("statechange", function () {
            if (installing.state === "installed" && navigator.serviceWorker.controller) {
              showUpdateBanner(installing);
            }
          });
        });
      })
      .catch(function () {
        // Ambiente sem suporte SW ou contexto não-HTTPS em rede externa
      });

    navigator.serviceWorker.addEventListener("controllerchange", function () {
      if (global.MwenyuSyncEngine && global.MwenyuSyncEngine.getState().syncing) {
        return;
      }
      window.location.reload();
    });

    navigator.serviceWorker.addEventListener("message", function (event) {
      if (event.data && event.data.type === "MW_TRIGGER_SYNC" && global.MwenyuSyncEngine) {
        global.MwenyuSyncEngine.syncNow("background-sync");
      }
    });
  }


  function bindLogoutCleanup() {
    const logoutForm = document.querySelector('form[action="/auth/logout"]');
    if (!logoutForm) {
      return;
    }
    logoutForm.addEventListener("submit", function () {
      try {
        const ctx = global.MwenyuSyncEngine ? global.MwenyuSyncEngine.readUserContext() : null;
        if (!ctx || !ctx.userScope || !global.MwenyuOutbox) {
          return;
        }
        // CT-SYNC-06 / RNF-OFF-04: remove rascunhos locais e operações já sincronizadas ao encerrar sessão
        global.MwenyuOutbox.clearSyncedOperations(ctx.userScope).catch(function () {});
        global.MwenyuOutbox
          .listDrafts(ctx.userScope)
          .then(function (drafts) {
            return Promise.all(
              (drafts || []).map(function (dr) {
                return global.MwenyuOutbox.deleteDraft(ctx.userScope, dr.draft_id);
              })
            );
          })
          .catch(function () {});
      } catch (_err) {
        // Nunca bloquear o logout por falha de limpeza local
      }
    });
  }

  function bootSyncLifecycle() {
    if (global.MwenyuSyncUi) {
      global.MwenyuSyncUi.init();
    }
    if (!global.MwenyuSyncEngine) {
      return;
    }

    const ctx = global.MwenyuSyncEngine.readUserContext();
    if (ctx.userScope && global.MwenyuOfflineDb) {
      global.MwenyuOfflineDb.requestPersistenceIfSupported();
    }

    bindLogoutCleanup();
    global.MwenyuSyncEngine.syncNow("startup");

    window.addEventListener("online", function () {
      global.MwenyuSyncEngine.syncNow("online");
    });

    window.addEventListener("offline", function () {
      global.MwenyuSyncEngine.pingServer();
    });

    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible") {
        global.MwenyuSyncEngine.syncNow("foreground");
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      registerServiceWorker();
      bootSyncLifecycle();
    });
  } else {
    registerServiceWorker();
    bootSyncLifecycle();
  }
})(window);
