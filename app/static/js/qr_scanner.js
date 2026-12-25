(function () {
  "use strict";

  const startBtn = document.getElementById("mw-qr-start-btn");
  const stopBtn = document.getElementById("mw-qr-stop-btn");
  const videoEl = document.getElementById("mw-qr-video");
  const statusEl = document.getElementById("mw-qr-camera-status");
  const tokenInput = document.getElementById("token_input");
  const verifyForm = document.getElementById("mw-qr-verify-form");

  if (!startBtn || !videoEl || !tokenInput || !verifyForm) {
    return;
  }

  let activeStream = null;
  let scanning = false;

  function setStatus(message) {
    if (statusEl) {
      statusEl.textContent = message;
    }
  }

  function stopCamera() {
    scanning = false;
    if (activeStream) {
      activeStream.getTracks().forEach(function (track) {
        track.stop();
      });
      activeStream = null;
    }
    videoEl.srcObject = null;
    videoEl.hidden = true;
    if (stopBtn) {
      stopBtn.hidden = true;
    }
    startBtn.hidden = false;
  }

  async function startCameraScan() {
    if (!("BarcodeDetector" in window) || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setStatus(
        "A leitura automática pela câmara não é suportada neste navegador. Utilize o campo manual abaixo ou abra o link do QR no telemóvel autenticado."
      );
      return;
    }

    try {
      const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
      activeStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" } },
        audio: false,
      });
      videoEl.srcObject = activeStream;
      videoEl.hidden = false;
      await videoEl.play();
      startBtn.hidden = true;
      if (stopBtn) {
        stopBtn.hidden = false;
      }
      scanning = true;
      setStatus("Câmara activa. Aponte para o código QR da carteira vacinal.");

      const tick = async function () {
        if (!scanning) {
          return;
        }
        try {
          const codes = await detector.detect(videoEl);
          if (codes && codes.length > 0 && codes[0].rawValue) {
            tokenInput.value = codes[0].rawValue;
            stopCamera();
            setStatus("Código QR detectado. A validar no servidor...");
            verifyForm.requestSubmit();
            return;
          }
        } catch (_err) {
          // Ignorar frame pontual inválido
        }
        window.requestAnimationFrame(tick);
      };
      window.requestAnimationFrame(tick);
    } catch (_err) {
      stopCamera();
      setStatus(
        "Não foi possível aceder à câmara (verifique permissões ou HTTPS). Utilize a verificação manual abaixo."
      );
    }
  }

  startBtn.addEventListener("click", startCameraScan);
  if (stopBtn) {
    stopBtn.addEventListener("click", function () {
      stopCamera();
      setStatus("Câmara encerrada.");
    });
  }
  window.addEventListener("pagehide", stopCamera);
})();
