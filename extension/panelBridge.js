// Puente entre el panel del servidor y la extension. Solo transporta mensajes: es el service
// worker quien decide que se puede pedir y comprueba de que pagina viene.

window.addEventListener("message", async ({ source, origin, data }) => {
  if (source !== window || origin !== location.origin || data?.channel !== "ytDownloadPanel") {
    return;
  }
  let response;
  try {
    response = await chrome.runtime.sendMessage(data.message);
  } catch {
    // La extension se recargo o actualizo con esta pestaña abierta.
    response = { ok: false, error: "La extensión se ha actualizado. Recarga esta página." };
  }
  window.postMessage({ channel: "ytDownloadExtension", requestId: data.requestId, response }, location.origin);
});
