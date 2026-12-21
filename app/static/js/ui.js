/* MWENYU Saúde Digital — Interacções UX, HTMX e Conectividade Informativa (CP03/CP04) */
(function () {
  "use strict";

  function getCsrfToken() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") : "";
  }

  function announce(message, isError) {
    var region = document.getElementById(isError ? "mw-live-alert" : "mw-live-status");
    if (!region) {
      return;
    }
    region.textContent = "";
    window.setTimeout(function () {
      region.textContent = message;
    }, 30);
  }

  function showGlobalError(message) {
    var container = document.getElementById("mw-htmx-error-box");
    if (container) {
      container.textContent = message;
      container.hidden = false;
    }
    announce(message, true);
  }

  function clearGlobalError() {
    var container = document.getElementById("mw-htmx-error-box");
    if (container) {
      container.hidden = true;
      container.textContent = "";
    }
  }

  /* 1. Injecção automática do cabeçalho X-CSRF-Token nos pedidos HTMX mutáveis */
  document.addEventListener("htmx:configRequest", function (event) {
    var verb = (event.detail.verb || "get").toUpperCase();
    if (verb !== "GET" && verb !== "HEAD" && verb !== "OPTIONS") {
      var token = getCsrfToken();
      if (token) {
        event.detail.headers["X-CSRF-Token"] = token;
      }
    }
  });

  /* 2. Prevenção de submissões duplicadas preservando name/value do botão clicado (ex.: wizard nav_action) */
  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form || form.tagName !== "FORM") {
      return;
    }
    if (form.dataset.mwSubmitting === "true") {
      event.preventDefault();
      return;
    }
    if (form.hasAttribute("hx-post") || form.hasAttribute("hx-get")) {
      return;
    }
    form.dataset.mwSubmitting = "true";
    window.setTimeout(function () {
      var buttons = form.querySelectorAll('button[type="submit"], input[type="submit"]');
      buttons.forEach(function (btn) {
        btn.disabled = true;
        btn.setAttribute("aria-busy", "true");
      });
    }, 0);
  });

  document.addEventListener("htmx:beforeRequest", function (event) {
    clearGlobalError();
    var elt = event.detail.elt;
    if (elt) {
      elt.setAttribute("aria-busy", "true");
      var submitBtns = elt.tagName === "FORM"
        ? elt.querySelectorAll('button[type="submit"]')
        : (elt.tagName === "BUTTON" ? [elt] : []);
      submitBtns.forEach(function (btn) {
        btn.disabled = true;
      });
    }
  });

  document.addEventListener("htmx:afterRequest", function (event) {
    var elt = event.detail.elt;
    if (elt) {
      elt.removeAttribute("aria-busy");
      var submitBtns = elt.tagName === "FORM"
        ? elt.querySelectorAll('button[type="submit"]')
        : (elt.tagName === "BUTTON" ? [elt] : []);
      submitBtns.forEach(function (btn) {
        btn.disabled = false;
      });
    }
  });

  document.addEventListener("htmx:afterSwap", function (event) {
    var target = event.detail.target;
    if (target && target.dataset && target.dataset.mwAnnounce) {
      announce(target.dataset.mwAnnounce, false);
    }
  });

  /* 3. Tratamento amigável de erros HTMX em Português de Portugal */
  document.addEventListener("htmx:responseError", function (event) {
    var status = event.detail.xhr ? event.detail.xhr.status : 0;
    if (status === 401) {
      showGlobalError("A sua sessão expirou. Inicie sessão novamente para continuar.");
    } else if (status === 403) {
      showGlobalError("Não tem permissão ou o pedido expirou. Recarregue a página e tente novamente.");
    } else if (status >= 500) {
      showGlobalError("Ocorreu um problema temporário no servidor. Tente novamente dentro de momentos.");
    } else {
      showGlobalError("Não foi possível concluir a operação. Verifique os dados e tente novamente.");
    }
  });

  document.addEventListener("htmx:sendError", function () {
    showGlobalError("Sem ligação ao servidor. Verifique a sua ligação à Internet e tente novamente.");
  });

  /* 4. Estado informativo de conectividade (offline/online — sincronização entra no CP08) */
  function syncConnectivityUi() {
    var online = navigator.onLine !== false;
    var banner = document.getElementById("mw-offline-banner");
    var badge = document.getElementById("mw-net-badge");
    var offlinePageStatus = document.getElementById("mw-offline-page-status");

    if (banner) {
      banner.hidden = online;
    }
    if (badge) {
      badge.textContent = online ? "Online" : "Sem Internet";
      badge.className = online ? "mw-badge mw-badge-success" : "mw-badge mw-badge-offline";
    }
    if (offlinePageStatus) {
      offlinePageStatus.textContent = online
        ? "Ligação detectada neste momento. Pode voltar à página inicial ou iniciar sessão."
        : "Sem ligação à Internet detectada neste dispositivo.";
    }
    if (!online) {
      announce("Ligação à Internet perdida. Algumas funcionalidades exigem rede.", true);
    }
  }

  window.addEventListener("online", function () {
    syncConnectivityUi();
    announce("Ligação à Internet restabelecida.", false);
  });
  window.addEventListener("offline", syncConnectivityUi);

  /* 5. Botão acessível para mostrar/ocultar palavra-passe */
  document.addEventListener("click", function (event) {
    var trigger = event.target.closest("[data-toggle-password]");
    if (!trigger) {
      return;
    }
    var targetId = trigger.getAttribute("data-toggle-password");
    var input = targetId ? document.getElementById(targetId) : null;
    if (!input) {
      return;
    }
    var showing = input.type === "text";
    input.type = showing ? "password" : "text";
    trigger.setAttribute("aria-pressed", showing ? "false" : "true");
    trigger.textContent = showing ? "Mostrar" : "Ocultar";
  });

  /* 6. Botão de recarregar na página /offline */
  document.addEventListener("click", function (event) {
    var reloadBtn = event.target.closest("[data-mw-reload]");
    if (reloadBtn) {
      window.location.reload();
    }
  });

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", syncConnectivityUi);
  } else {
    syncConnectivityUi();
  }
})();
