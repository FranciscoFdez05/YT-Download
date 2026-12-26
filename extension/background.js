// Service worker: unico punto que habla con el servidor o con la app, que ofrece la misma API. El content script no puede hacerlo,
// porque YouTube es https y el navegador bloquearia sus peticiones a un servidor http.
//
// No hay temporizadores: es el content script quien pregunta cada poco, y cada mensaje
// mantiene vivo este proceso, que Chrome detiene tras 30 s sin actividad.

importScripts("settings.js");

const requestTimeoutMs = 15000;
const jobIdPattern = /^[0-9a-f]{32}$/;
const videoUrlPattern = /^https:\/\/www\.youtube\.com\/watch\?v=[A-Za-z0-9_-]{11}$/;
const validQualities = ["best", "1080", "720", "480", "audio"];

// Trabajos cuya descarga en el navegador se esta creando ahora mismo. Evita que dos pestañas
// que siguen el mismo trabajo lo descarguen dos veces.
const startingJobs = new Set();

// El token no debe quedar al alcance de los content scripts.
chrome.storage.local.setAccessLevel({ accessLevel: "TRUSTED_CONTEXTS" });

// Error con un mensaje para el usuario. Si es temporal, merece la pena volver a preguntar.
class ServerError extends Error {
  constructor(message, isTemporary = false) {
    super(message);
    this.isTemporary = isTemporary;
  }
}

// --- Peticiones al servidor ---

async function loadConfig() {
  const { serverUrl, token, quality } = await chrome.storage.local.get(["serverUrl", "token", "quality"]);
  if (!serverUrl || !token) {
    chrome.runtime.openOptionsPage();
    throw new ServerError("Conecta primero la app o tu servidor en las opciones.");
  }
  return { serverUrl, token, quality: validQualities.includes(quality) ? quality : "best" };
}

function getErrorMessage(serverUrl, status, serverMessage) {
  if (status === 401 && serverUrl === appUrl) {
    return "La app no reconoce la extensión. Vuelve a conectarla en las opciones.";
  }
  if (status === 401) {
    return "El token no es correcto. Revísalo en las opciones de la extensión.";
  }
  if (serverMessage) {
    return serverMessage;
  }
  if (status === 502 || status === 503 || status === 504) {
    return "El servidor está arrancando o no responde. Inténtalo en un momento.";
  }
  return `El servidor respondió con un error (${status}).`;
}

async function callServer({ serverUrl, token }, path, options = {}) {
  let response;
  try {
    response = await fetch(`${serverUrl}${path}`, {
      method: options.method ?? "GET",
      headers: {
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(options.body ? { "Content-Type": "application/json" } : {})
      },
      body: options.body ? JSON.stringify(options.body) : undefined,
      credentials: "omit",
      cache: "no-store",
      // Seguir una redireccion podria entregar el token a otro servidor.
      redirect: "error",
      signal: AbortSignal.timeout(requestTimeoutMs)
    });
  } catch (error) {
    console.error("Error de red:", error.message);
    const message = serverUrl === appUrl
      ? "La app no responde. Comprueba que está abierta: su icono aparece junto al reloj."
      : "No se puede conectar con el servidor. Comprueba que está encendido y la URL.";
    throw new ServerError(message, true);
  }

  // Sin cuerpo (204) o con una pagina de error de un proxy, no hay JSON.
  const responseBody = await response.json().catch(() => null);
  if (!response.ok) {
    const isTemporary = response.status === 429 || (response.status >= 502 && response.status <= 504);
    throw new ServerError(getErrorMessage(serverUrl, response.status, responseBody?.error), isTemporary);
  }
  return responseBody;
}

// --- Entrega del archivo al navegador ---

// Relacion entre trabajos y descargas. En storage.session para que sobreviva si Chrome
// reinicia el service worker.
async function getTransferId(jobId) {
  const transferKey = `transfer:${jobId}`;
  return (await chrome.storage.session.get(transferKey))[transferKey];
}

async function startTransfer(config, jobId, fileUrl) {
  // La ruta viene del servidor: se comprueba que no lleve la descarga a otro sitio.
  const downloadUrl = new URL(fileUrl, config.serverUrl);
  if (downloadUrl.origin !== config.serverUrl) {
    throw new ServerError("El servidor devolvió un enlace de descarga no válido.");
  }
  let downloadId;
  try {
    downloadId = await chrome.downloads.download({ url: downloadUrl.href, conflictAction: "uniquify" });
  } catch (error) {
    console.error("Error al iniciar la descarga:", error.message);
    throw new ServerError("El navegador no pudo iniciar la descarga.");
  }
  await chrome.storage.session.set({ [`transfer:${jobId}`]: downloadId });
}

async function getTransferStatus(config, jobId, downloadId) {
  const [downloadItem] = await chrome.downloads.search({ id: downloadId });
  if (downloadItem?.state === "in_progress") {
    const hasTotal = downloadItem.totalBytes > 0;
    return {
      status: "transferring",
      percent: hasTotal ? (100 * downloadItem.bytesReceived) / downloadItem.totalBytes : 0
    };
  }

  await chrome.storage.session.remove(`transfer:${jobId}`);
  if (downloadItem?.state === "complete") {
    return { status: "completed", title: downloadItem.filename.split(/[\\/]/).pop() };
  }
  if (!downloadItem || downloadItem.error === "USER_CANCELED") {
    // Ya no lo quiere: se borra del servidor sin esperar a que caduque.
    await callServer(config, `/api/downloads/${jobId}`, { method: "DELETE" }).catch(() => {});
    throw new ServerError("Descarga cancelada.");
  }
  console.error("Descarga interrumpida:", downloadItem.error);
  throw new ServerError("El navegador interrumpió la descarga. Pulsa otra vez para reintentarlo.");
}

// --- Mensajes ---

async function downloadVideo({ url }) {
  if (!videoUrlPattern.test(url)) {
    throw new ServerError("URL de video no válida.");
  }
  const config = await loadConfig();
  const { jobId } = await callServer(config, "/api/downloads", {
    method: "POST",
    body: { url, quality: config.quality }
  });
  return { jobId };
}

async function checkStatus({ jobId }) {
  if (!jobIdPattern.test(jobId)) {
    throw new ServerError("Descarga desconocida.");
  }
  const config = await loadConfig();
  const transferId = await getTransferId(jobId);
  if (transferId !== undefined) {
    return getTransferStatus(config, jobId, transferId);
  }
  if (startingJobs.has(jobId)) {
    return { status: "transferring", percent: 0 };
  }

  const job = await callServer(config, `/api/downloads/${jobId}`);
  if (job.status === "error") {
    throw new ServerError(job.error ?? "La descarga falló en el servidor.");
  }
  if (job.status !== "ready") {
    return { status: job.status, percent: job.percent, title: job.title };
  }

  // Se vuelve a mirar: otra pestaña pudo adelantarse mientras respondia el servidor.
  if (!startingJobs.has(jobId) && (await getTransferId(jobId)) === undefined) {
    startingJobs.add(jobId);
    try {
      await startTransfer(config, jobId, job.fileUrl);
    } finally {
      startingJobs.delete(jobId);
    }
  }
  return { status: "transferring", percent: 0, title: job.title };
}

async function testConnection({ serverUrl, token }) {
  const { ytDlpVersion, freeBytes, version } = await callServer({ serverUrl, token }, "/api/status");
  return { ytDlpVersion, freeBytes, version };
}

// --- App para Windows ---

// La app reconoce a la extension por su ID, que el navegador pone en la cabecera Origin.
async function connectApp() {
  const { token } = await callServer({ serverUrl: appUrl }, "/api/pair", { method: "POST" });
  return { token };
}

async function getAppStatus() {
  const { serverUrl, token } = await loadConfig();
  if (serverUrl !== appUrl) {
    throw new ServerError("La extensión no está conectada con la app.");
  }
  const { ytDlpVersion, componentsError, isAutostartEnabled, version } =
    await callServer({ serverUrl, token }, "/api/status");
  return { ytDlpVersion, componentsError, isAutostartEnabled, version };
}

async function setAppAutostart({ isEnabled }) {
  const { token } = await loadConfig();
  const { isAutostartEnabled } = await callServer({ serverUrl: appUrl, token }, "/api/autostart", {
    method: "PUT",
    body: { isEnabled }
  });
  return { isAutostartEnabled };
}

// --- Configuracion desde el panel del servidor ---

// El puente esta en todos los puertos del servidor, porque los permisos no los distinguen. Solo
// se atiende a la URL configurada: en otro puerto puede haber una web distinta.
async function loadPanelConfig(sender) {
  const savedConfig = await chrome.storage.local.get(["serverUrl", "token", "quality"]);
  return savedConfig.serverUrl && new URL(sender.url).origin === savedConfig.serverUrl ? savedConfig : null;
}

// Combina lo escrito en el panel con lo guardado: sin token nuevo, se conserva el actual.
async function readPanelForm(message, sender) {
  const savedConfig = await loadPanelConfig(sender);
  if (!savedConfig) {
    throw new ServerError("La extensión ya no usa esta dirección. Abre el panel en la que tiene configurada.");
  }
  if (!validQualities.includes(message.quality)) {
    throw new ServerError("Calidad no válida.");
  }
  const { settings, error } = validateSettings({ ...message, token: message.token || savedConfig.token });
  if (error) {
    throw new ServerError(error);
  }
  const hasPermission = await chrome.permissions.contains({ origins: [getPermissionPattern(settings.serverUrl)] });
  return { settings, hasPermission };
}

// El token no se devuelve: el panel no lo necesita para cambiarlo.
async function getPanelSettings(message, sender) {
  const savedConfig = await loadPanelConfig(sender);
  if (!savedConfig) {
    return { isManageable: false };
  }
  const { serverUrl, quality } = savedConfig;
  return { isManageable: true, serverUrl, quality: validQualities.includes(quality) ? quality : "best" };
}

async function savePanelSettings(message, sender) {
  const { settings, hasPermission } = await readPanelForm(message, sender);
  if (!hasPermission) {
    await chrome.storage.session.set({ pendingSettings: settings });
    await chrome.runtime.openOptionsPage();
    return { needsPermission: true };
  }
  await saveSettings(settings);
  return { needsPermission: false, serverUrl: settings.serverUrl };
}

async function testPanelSettings(message, sender) {
  const { settings, hasPermission } = await readPanelForm(message, sender);
  // Sin permiso no se prueba: el token guardado acabaria en un servidor que nadie ha aceptado.
  if (!hasPermission) {
    throw new ServerError("Es un servidor nuevo: pulsa Guardar para aceptar el permiso y pruébalo después.");
  }
  return testConnection(settings);
}

const messageHandlers = { downloadVideo, checkStatus };
// Solo para las paginas de la extension: manejan el token.
const pageMessageHandlers = { testConnection, connectApp, getAppStatus, setAppAutostart };
// Para el puente del panel. Cada uno comprueba que la pagina es la del servidor configurado.
const panelMessageHandlers = { getPanelSettings, savePanelSettings, testPanelSettings };

function getAvailableHandlers(sender) {
  if (sender.url?.startsWith(chrome.runtime.getURL(""))) {
    return pageMessageHandlers;
  }
  return sender.url?.startsWith("https://www.youtube.com/") ? messageHandlers : panelMessageHandlers;
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  const availableHandlers = getAvailableHandlers(sender);
  if (sender.id !== chrome.runtime.id || !Object.hasOwn(availableHandlers, message?.type)) {
    return false;
  }

  availableHandlers[message.type](message, sender)
    .then((result) => sendResponse({ ok: true, ...result }))
    .catch((error) => {
      const isExpected = error instanceof ServerError;
      if (!isExpected) {
        console.error("Error inesperado:", error);
      }
      sendResponse({
        ok: false,
        error: isExpected ? error.message : "Error inesperado en la extensión.",
        isTemporary: isExpected && error.isTemporary
      });
    });
  // true mantiene abierto el canal hasta que se responda.
  return true;
});

chrome.action.onClicked.addListener(() => chrome.runtime.openOptionsPage());
chrome.runtime.onInstalled.addListener(async ({ reason }) => {
  if (reason === "install") {
    chrome.runtime.openOptionsPage();
  }
  // Chrome olvida los scripts registrados al actualizar la extension.
  const { serverUrl } = await chrome.storage.local.get("serverUrl");
  if (serverUrl) {
    await registerPanelBridge(serverUrl);
  }
});
