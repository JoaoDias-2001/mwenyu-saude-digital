"""Aplica correcções cirúrgicas identificadas na Fase 0/3 do CP10 (SIM-NET-05 e CT-SYNC-06).

1. SIM-NET-05 / CT-SYNC-03: devolve result_code="ALREADY_SYNCED" em replays idempotentes SYNCED.
2. CT-SYNC-06 / RNF-OFF-04: limpa rascunhos locais e recibos sincronizados no logout do utilizador.
"""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def patch_sync_service() -> bool:
    target = PROJECT_ROOT / "app" / "services" / "sync" / "sync_service.py"
    txt = target.read_text(encoding="utf-8")
    if "ALREADY_SYNCED" in txt:
        return False

    old_snippet = (
        "        result_code=receipt.result_code,\n"
        "        result_message=receipt.result_message,\n"
    )
    new_snippet = (
        '        result_code="ALREADY_SYNCED" if (replayed and receipt.status == "SYNCED") else receipt.result_code,\n'
        "        result_message=receipt.result_message,\n"
    )
    if old_snippet not in txt:
        raise RuntimeError("Bloco alvo não encontrado em app/services/sync/sync_service.py")
    target.write_text(txt.replace(old_snippet, new_snippet, 1), encoding="utf-8", newline="\n")
    return True


def patch_pwa_bootstrap_logout_cleanup() -> bool:
    target = PROJECT_ROOT / "app" / "static" / "js" / "offline" / "pwa-bootstrap.js"
    txt = target.read_text(encoding="utf-8")
    if "bindLogoutCleanup" in txt:
        return False

    hook_fn = """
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
"""
    anchor = "  function bootSyncLifecycle() {"
    if anchor not in txt:
        raise RuntimeError("Âncora bootSyncLifecycle não encontrada em pwa-bootstrap.js")
    txt = txt.replace(anchor, hook_fn + "\n" + anchor, 1)

    call_anchor = '    global.MwenyuSyncEngine.syncNow("startup");'
    if call_anchor not in txt:
        raise RuntimeError("Âncora syncNow('startup') não encontrada em pwa-bootstrap.js")
    txt = txt.replace(call_anchor, "    bindLogoutCleanup();\n" + call_anchor, 1)

    target.write_text(txt, encoding="utf-8", newline="\n")
    return True


def main() -> int:
    c1 = patch_sync_service()
    c2 = patch_pwa_bootstrap_logout_cleanup()
    print(f"[OK] sync_service.py ALREADY_SYNCED: {'actualizado' if c1 else 'já conforme'}")
    print(f"[OK] pwa-bootstrap.js limpeza no logout: {'actualizado' if c2 else 'já conforme'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
