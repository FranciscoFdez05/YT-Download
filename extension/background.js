// Service worker: puente entre el content script y el host nativo.

const nativeHostName = "com.franciscofdez05.ytdlp";
const downloadMessageType = "downloadVideo";

// Chrome detiene el service worker tras 30 s inactivo y una descarga puede durar mas.
const keepAliveIntervalMs = 20000;

// Evita dos procesos de yt-dlp escribiendo a la vez los mismos archivos temporales.
const activeDownloads = new Set();

// Textos de chrome.runtime.lastError que merecen una explicacion concreta.
const nativeErrorMessages = [
  {
    pattern: /host not found/i,
    message: "Host nativo no instalado. Ejecuta install.bat y reinicia el navegador."
  },
  {
    pattern: /forbidden/i,
    message: "El ID de la extensión no está autorizado en allowed_origins del host nativo."
  },
  {
    pattern: /has exited|failed to start/i,
    message: "El host nativo no pudo arrancar o se cerró. Comprueba que Python está en el PATH."
  },
  {
    pattern: /communicating/i,
    message: "Respuesta no válida del host nativo. Revisa host.log."
  }
];

function translateNativeError(errorText) {
  const knownError = nativeErrorMessages.find(({ pattern }) => pattern.test(errorText));
  return knownError ? knownError.message : `Error del host nativo: ${errorText}`;
}

function isValidResponse(hostResponse) {
  return typeof hostResponse?.ok === "boolean" && typeof hostResponse.message === "string";
}

function downloadVideo(videoUrl, sendResponse) {
  if (activeDownloads.has(videoUrl)) {
    sendResponse({ ok: false, message: "Este video ya se está descargando.", filePath: null });
    return;
  }

  activeDownloads.add(videoUrl);
  const keepAliveTimer = setInterval(() => chrome.runtime.getPlatformInfo(() => {}), keepAliveIntervalMs);

  const finishDownload = (downloadResult) => {
    clearInterval(keepAliveTimer);
    activeDownloads.delete(videoUrl);
    sendResponse(downloadResult);
  };
  const failDownload = (errorText) => {
    console.error("Error de Native Messaging:", errorText);
    finishDownload({ ok: false, message: translateNativeError(errorText), filePath: null });
  };

  try {
    chrome.runtime.sendNativeMessage(nativeHostName, { url: videoUrl }, (hostResponse) => {
      // lastError solo es valido dentro de este callback: se lee antes que nada.
      const nativeError = chrome.runtime.lastError;
      if (nativeError) {
        failDownload(nativeError.message);
      } else if (!isValidResponse(hostResponse)) {
        failDownload("respuesta con un formato desconocido");
      } else {
        finishDownload(hostResponse);
      }
    });
  } catch (error) {
    // Sin esto, el video quedaria marcado como en descarga hasta cerrar el navegador.
    failDownload(error.message);
  }
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (sender.id !== chrome.runtime.id || message?.type !== downloadMessageType) {
    return false;
  }
  downloadVideo(message.videoUrl, sendResponse);
  // true mantiene abierto el canal hasta que el host responda.
  return true;
});
