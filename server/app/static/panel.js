// Panel del servidor: archivos temporales, HTTPS, extension y actualizaciones.

const refreshMs = 5000;
const testTimeoutMs = 8000;
const extensionDetectMs = 3000;
// Mayor que el limite de la propia extension, para que llegue su mensaje de error.
const extensionRequestMs = 20000;
const bytesPerMegabyte = 1024 ** 2;
const bytesPerGigabyte = 1024 ** 3;
const tokenKey = "apiToken";
const qualityNames = { best: "Mejor calidad", audio: "Solo audio" };
// Pasos que anuncia docker-update.sh, en orden.
const updatePhases = {
  checking: "Comprobar el servidor",
  downloading: "Descargar el código",
  building: "Construir la imagen",
  starting: "Arrancar la versión nueva",
  waiting: "Comprobar que funciona"
};

const getElement = (id) => document.getElementById(id);

// Estado del HTTPS de la ultima respuesta.
let httpsInfo = null;
// Estado de la actualizacion de la ultima respuesta.
let updateInfo = null;

function showMessage(element, text, kind = "") {
  element.textContent = text;
  element.className = `message ${kind}`;
}

// --- Sesion y peticiones ---

function showLogin(message = "") {
  sessionStorage.removeItem(tokenKey);
  getElement("panel").hidden = true;
  getElement("logoutButton").hidden = true;
  getElement("loginForm").hidden = false;
  showMessage(getElement("loginMessage"), message, "error");
}

async function callServer(path, method = "GET", body = undefined) {
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: {
        Authorization: `Bearer ${sessionStorage.getItem(tokenKey)}`,
        ...(body ? { "Content-Type": "application/json" } : {})
      },
      body: body ? JSON.stringify(body) : undefined,
      cache: "no-store"
    });
  } catch {
    throw new Error("No se puede conectar con el servidor.");
  }
  if (response.ok) {
    return response;
  }
  const errorBody = await response.json().catch(() => null);
  if (response.status === 401) {
    showLogin("El token no es correcto.");
  }
  throw new Error(errorBody?.error ?? `El servidor respondió con un error (${response.status}).`);
}

async function openPanel() {
  await refreshJobs(true);
  getElement("loginForm").hidden = true;
  getElement("panel").hidden = false;
  getElement("logoutButton").hidden = false;
  await refreshHttps(true);
}

async function login(event) {
  event.preventDefault();
  const token = getElement("tokenInput").value.trim();
  // Una cabecera HTTP no admite otros caracteres.
  if (!/^[\x21-\x7e]+$/.test(token)) {
    showMessage(getElement("loginMessage"), "El token no es correcto.", "error");
    return;
  }
  sessionStorage.setItem(tokenKey, token);
  try {
    await openPanel();
    getElement("tokenInput").value = "";
  } catch (error) {
    showLogin(error.message);
  }
}

// Ejecuta una accion con su boton desactivado y muestra el resultado.
async function runAction(button, messageElement, action) {
  button.disabled = true;
  showMessage(messageElement, "Un momento...");
  try {
    showMessage(messageElement, await action(), "success");
  } catch (error) {
    showMessage(messageElement, error.message, "error");
  } finally {
    button.disabled = false;
  }
}

// --- Archivos temporales ---

function formatBytes(bytes) {
  return bytes >= bytesPerGigabyte
    ? `${(bytes / bytesPerGigabyte).toFixed(1)} GB`
    : `${(bytes / bytesPerMegabyte).toFixed(1)} MB`;
}

function describeStatus(job) {
  if (job.isTransferring) {
    return "Enviándose al navegador";
  }
  switch (job.status) {
    case "queued":
      return "En cola";
    case "downloading":
      return `Descargando, ${Math.round(job.percent)} %`;
    case "merging":
      return "Procesando";
    case "ready":
      return `Listo, caduca en ${Math.ceil(job.expiresInSeconds / 60)} min`;
    default:
      return job.error ?? "Ha fallado";
  }
}

function createJobItem(job) {
  const title = document.createElement("div");
  title.className = "jobTitle";
  title.textContent = job.title ?? "Video sin título todavía";

  const details = document.createElement("div");
  details.className = job.status === "error" ? "hint error" : "hint";
  const quality = qualityNames[job.quality] ?? `${job.quality}p`;
  const size = job.sizeBytes ? [formatBytes(job.sizeBytes)] : [];
  details.textContent = [describeStatus(job), quality, ...size].join(" · ");

  const info = document.createElement("div");
  info.className = "jobInfo";
  info.append(title, details);

  const isFinished = job.status === "ready" || job.status === "error";
  const button = document.createElement("button");
  button.type = "button";
  button.className = "secondary";
  button.dataset.jobId = job.jobId;
  button.textContent = isFinished ? "Borrar" : "Cancelar";
  button.setAttribute("aria-label", `${button.textContent}: ${title.textContent}`);
  button.disabled = job.isTransferring;
  button.addEventListener("click", () =>
    runAction(button, getElement("jobsMessage"), async () => {
      await callServer(`/api/jobs/${job.jobId}`, "DELETE");
      await refreshJobs();
      return isFinished ? "Borrado." : "Cancelado.";
    })
  );

  const item = document.createElement("li");
  item.append(info, button);
  return item;
}

function renderJobs(jobs) {
  const jobList = getElement("jobList");
  // Al rehacer la lista se perderia el foco de quien navega con el teclado.
  const focusedJobId = jobList.contains(document.activeElement) ? document.activeElement.dataset.jobId : null;
  jobList.replaceChildren(...jobs.map(createJobItem));
  if (focusedJobId) {
    jobList.querySelector(`[data-job-id="${focusedJobId}"]`)?.focus();
  }
  getElement("emptyText").hidden = jobs.length > 0;
  getElement("clearButton").disabled = !jobs.some(
    (job) => ["ready", "error"].includes(job.status) && !job.isTransferring
  );
}

async function refreshJobs(shouldFillLimits = false) {
  const { jobs, usedBytes, freeBytes, limits } = await (await callServer("/api/jobs")).json();
  renderJobs(jobs);
  const maxBytes = limits.maxTmpGb * bytesPerGigabyte;
  getElement("usageBar").value = Math.min(1, usedBytes / maxBytes);
  getElement("usageText").textContent =
    `${formatBytes(usedBytes)} de ${formatBytes(maxBytes)} en uso. ${formatBytes(freeBytes)} libres en el disco.`;
  getElement("resetLimitsButton").disabled = !limits.isCustomized;
  getElement("limitsSource").textContent = limits.isCustomized
    ? "Elegidos en este panel: prevalecen sobre los del .env."
    : "Son los del .env del servidor.";
  // En los refrescos periodicos no: borraria lo que se este escribiendo.
  if (shouldFillLimits) {
    getElement("fileTtlInput").value = limits.fileTtlMinutes;
    getElement("maxFilesizeInput").value = limits.maxFilesizeGb;
    getElement("maxTmpInput").value = limits.maxTmpGb;
    getElement("minFreeInput").value = limits.minFreeGb;
  }
}

function clearJobs() {
  if (!confirm("¿Borrar todos los videos terminados del servidor? Los que se están enviando se conservan.")) {
    return;
  }
  runAction(getElement("clearButton"), getElement("jobsMessage"), async () => {
    const { removedCount } = await (await callServer("/api/jobs", "DELETE")).json();
    return `Borrados: ${removedCount}.`;
  }).then(() => refreshJobs().catch(() => {}));
}

function saveLimits(event) {
  event.preventDefault();
  runAction(event.submitter, getElement("limitsMessage"), async () => {
    await callServer("/api/limits", "PUT", {
      fileTtlMinutes: Number(getElement("fileTtlInput").value),
      maxFilesizeGb: Number(getElement("maxFilesizeInput").value),
      maxTmpGb: Number(getElement("maxTmpInput").value),
      minFreeGb: Number(getElement("minFreeInput").value)
    });
    await refreshJobs(true);
    return "Límites guardados. Ya están en vigor.";
  });
}

function resetLimits() {
  runAction(getElement("resetLimitsButton"), getElement("limitsMessage"), async () => {
    await callServer("/api/limits", "DELETE");
    return "Se usan los límites del .env.";
  }).then(() => refreshJobs(true).catch(() => {}));
}

// --- HTTPS ---

function getHttpsUrl() {
  return `https://${location.hostname}:${httpsInfo.httpsPort}`;
}

function describeHttps() {
  if (httpsInfo.isManagedByEnvironment) {
    return "Activo con el certificado de Tailscale. Se configura en el .env del servidor.";
  }
  if (!httpsInfo.isAvailable) {
    return "Este servidor no tiene un proxy Caddy que configurar.";
  }
  if (httpsInfo.isActive) {
    return `Activo en ${getHttpsUrl()}. Usa esa URL en la extensión.`;
  }
  return httpsInfo.certificates.length > 0
    ? "Certificado emitido. Falta instalarlo en tus equipos y activar el HTTPS."
    : "Desactivado: el token y los videos viajan sin cifrar por la red.";
}

function createCertificateItem({ name, expiresAt, error }) {
  const item = document.createElement("li");
  item.className = error ? "hint error" : "hint";
  item.textContent = error ?? `${name}: válido hasta ${new Date(expiresAt).toLocaleString("es")}. Se renueva solo.`;
  return item;
}

function renderHttps(shouldFillNames) {
  const { isAvailable, isActive, certificates, suggestedNames } = httpsInfo;
  const hasCertificate = certificates.length > 0;
  getElement("httpsStatus").textContent = describeHttps();
  getElement("certificateList").replaceChildren(...certificates.map(createCertificateItem));
  getElement("httpsControls").hidden = !isAvailable;
  getElement("namesInput").disabled = isActive;
  getElement("issueButton").disabled = isActive;
  getElement("downloadButton").disabled = !hasCertificate;
  getElement("testButton").disabled = !hasCertificate;
  getElement("activeButton").disabled = !hasCertificate;
  getElement("activeButton").textContent = isActive ? "Desactivar HTTPS" : "Activar HTTPS";
  if (shouldFillNames) {
    const names = hasCertificate ? certificates.map(({ name }) => name) : suggestedNames;
    getElement("namesInput").value = names.join("\n");
  }
}

async function refreshHttps(shouldFillNames = false) {
  httpsInfo = await (await callServer("/api/https")).json();
  renderHttps(shouldFillNames);
}

// Los botones dependen del estado: se repintan al terminar, tambien si la accion ha fallado.
async function runHttpsAction(button, action) {
  await runAction(button, getElement("httpsMessage"), action);
  renderHttps(false);
}

function issueCertificate(event) {
  event.preventDefault();
  const names = getElement("namesInput").value.split(/[\s,]+/).filter(Boolean);
  runHttpsAction(getElement("issueButton"), async () => {
    httpsInfo = await (await callServer("/api/https/certificate", "POST", { names })).json();
    renderHttps(true);
    return "Certificado emitido. Descárgalo e instálalo en cada equipo.";
  });
}

function downloadCertificate() {
  runHttpsAction(getElement("downloadButton"), async () => {
    const certificateUrl = URL.createObjectURL(await (await callServer("/api/https/ca.crt")).blob());
    const link = document.createElement("a");
    link.href = certificateUrl;
    link.download = "YT-Download-CA.crt";
    link.click();
    // El navegador lee el contenido despues del clic.
    setTimeout(() => URL.revokeObjectURL(certificateUrl), 10000);
    return "Certificado descargado.";
  });
}

// Solo el navegador sabe si este equipo confia en el certificado. La respuesta no se puede
// leer, por ser de otro origen, pero que llegue ya demuestra que lo ha aceptado.
async function isCertificateTrusted() {
  try {
    await fetch(getHttpsUrl(), { mode: "no-cors", cache: "no-store", signal: AbortSignal.timeout(testTimeoutMs) });
    return true;
  } catch {
    return false;
  }
}

function testCertificate() {
  runHttpsAction(getElement("testButton"), async () => {
    if (await isCertificateTrusted()) {
      return "Este equipo confía en el certificado.";
    }
    throw new Error(
      `Este equipo no confía en el certificado o no llega al puerto ${httpsInfo.httpsPort}. ` +
        `Si acabas de instalarlo, reinicia el navegador. Para ver el motivo, abre ${getHttpsUrl()}`
    );
  });
}

function toggleHttps() {
  const shouldActivate = !httpsInfo.isActive;
  const question = shouldActivate
    ? "¿Activar el HTTPS? Los equipos sin el certificado instalado verán un aviso al entrar por HTTPS."
    : "¿Desactivar el HTTPS? La extensión dejará de funcionar si usa la URL https://.";
  if (!confirm(question)) {
    return;
  }
  runHttpsAction(getElement("activeButton"), async () => {
    httpsInfo = await (await callServer("/api/https", "PUT", { isActive: shouldActivate })).json();
    if (!shouldActivate && location.protocol === "https:") {
      // Esta pagina ha dejado de existir en el puerto HTTPS.
      location.href = `http://${location.hostname}:${httpsInfo.httpPort}/`;
    }
    return shouldActivate ? `HTTPS activado en ${getHttpsUrl()}` : "HTTPS desactivado.";
  });
}

// --- Extension ---

// La extension pone un puente en esta pagina que responde a estos mensajes. Si no contesta, no
// esta instalada o todavia no esta conectada a este servidor.
function callExtension(type, values = {}, timeoutMs = extensionRequestMs) {
  const requestId = `${Date.now()}-${Math.random()}`;
  return new Promise((resolve, reject) => {
    const finish = (settle, value) => {
      clearTimeout(timeoutId);
      window.removeEventListener("message", receive);
      settle(value);
    };
    const receive = ({ source, data }) => {
      if (source !== window || data?.channel !== "ytDownloadExtension" || data.requestId !== requestId) {
        return;
      }
      if (data.response?.ok) {
        finish(resolve, data.response);
      } else {
        finish(reject, new Error(data.response?.error ?? "La extensión no ha podido responder."));
      }
    };
    const timeoutId = setTimeout(() => finish(reject, new Error("La extensión no responde.")), timeoutMs);
    window.addEventListener("message", receive);
    window.postMessage({ channel: "ytDownloadPanel", requestId, message: { ...values, type } }, location.origin);
  });
}

async function refreshExtension() {
  const statusElement = getElement("extensionStatus");
  let settings;
  try {
    settings = await callExtension("getPanelSettings", {}, extensionDetectMs);
  } catch {
    getElement("extensionForm").hidden = true;
    statusElement.textContent =
      `No se detecta la extensión. Pulsa su icono, guarda la URL ${location.origin} con el token y recarga esta ` +
      "página. Si ya estaba configurada, actualízala.";
    return;
  }
  getElement("extensionForm").hidden = !settings.isManageable;
  if (!settings.isManageable) {
    statusElement.textContent =
      "La extensión usa otra dirección, por ejemplo con otro puerto o sin HTTPS. Abre el panel en esa URL, o " +
      `pulsa el icono de la extensión y cámbiala por ${location.origin}`;
    return;
  }
  statusElement.textContent = "Conectada. Los cambios solo afectan a este navegador.";
  getElement("extensionUrlInput").value = settings.serverUrl;
  getElement("extensionTokenInput").value = "";
  getElement("extensionQualitySelect").value = settings.quality;
}

function readExtensionForm() {
  return {
    serverUrl: getElement("extensionUrlInput").value,
    token: getElement("extensionTokenInput").value.trim(),
    quality: getElement("extensionQualitySelect").value
  };
}

function saveExtension(event) {
  event.preventDefault();
  runAction(event.submitter, getElement("extensionMessage"), async () => {
    const { needsPermission, serverUrl } = await callExtension("savePanelSettings", readExtensionForm());
    if (needsPermission) {
      return "Falta aceptar el permiso: pulsa Guardar en la página de la extensión que se ha abierto.";
    }
    getElement("extensionUrlInput").value = serverUrl;
    getElement("extensionTokenInput").value = "";
    return serverUrl === location.origin
      ? "Opciones guardadas."
      : `Opciones guardadas. Para volver a cambiarlas, abre el panel en ${serverUrl}`;
  });
}

function testExtension() {
  runAction(getElement("testExtensionButton"), getElement("extensionMessage"), async () => {
    const { version, ytDlpVersion, freeBytes } = await callExtension("testPanelSettings", readExtensionForm());
    if (!ytDlpVersion) {
      throw new Error("El servidor responde, pero yt-dlp no funciona. Ejecuta ./docker-update.sh.");
    }
    return `Conexión correcta. Servidor ${version}, yt-dlp ${ytDlpVersion}, ${formatBytes(freeBytes)} libres.`;
  });
}

// --- Actualizacion ---

const isUpdating = () => Boolean(updateInfo?.isActive);

function describeUpdate() {
  switch (updateInfo.status) {
    case "pending":
      return ["Petición enviada. El vigilante la recogerá en menos de un minuto."];
    case "running":
      return updateInfo.phase === "rollingBack"
        ? ["La versión nueva no funciona. Volviendo a la anterior...", "error"]
        : ["Actualizando. El servidor dejará de responder un momento."];
    case "succeeded":
      return [`Última actualización correcta: ${formatUpdateDate()}.`, "success"];
    case "failed":
      return [`La última actualización falló: ${formatUpdateDate()}. Mira el registro.`, "error"];
    case "expired":
      return ["Nadie recogió la última petición. Revisa el vigilante.", "error"];
    case "interrupted":
      return ["La última actualización no terminó. Revisa el servidor.", "error"];
    default:
      return [""];
  }
}

function formatUpdateDate() {
  return new Date(updateInfo.finishedAt * 1000).toLocaleString("es");
}

function renderUpdateSteps() {
  const phases = Object.keys(updatePhases);
  const currentIndex = phases.indexOf(updateInfo.phase);
  const stepList = getElement("updateSteps");
  stepList.hidden = currentIndex < 0;
  stepList.replaceChildren(
    ...phases.map((phase, index) => {
      const item = document.createElement("li");
      item.textContent = index < currentIndex ? `${updatePhases[phase]}: hecho` : updatePhases[phase];
      if (index === currentIndex) {
        item.setAttribute("aria-current", "step");
      }
      return item;
    })
  );
}

function renderUpdate() {
  const { isActive, isWatcherAlive, output } = updateInfo;
  showMessage(getElement("updateMessage"), ...describeUpdate());
  renderUpdateSteps();
  // Mientras actualiza, el vigilante no da señales, y es normal.
  getElement("watcherText").hidden = isActive || isWatcherAlive;
  getElement("updateButton").disabled = isActive || !isWatcherAlive;
  getElement("updateDetails").hidden = !output;
  getElement("updateOutput").textContent = output;
}

async function refreshUpdate() {
  const wasUpdating = isUpdating();
  updateInfo = await (await callServer("/api/update")).json();
  renderUpdate();
  if (wasUpdating && !isUpdating()) {
    await refreshVersion();
    if (updateInfo.status === "succeeded") {
      showMessage(getElement("updateMessage"), "Actualización correcta. Recarga la página para usar el panel nuevo.", "success");
    }
  }
}

async function refreshVersion(isForced = false) {
  const [version, server] = await Promise.all([
    callServer(`/api/update/version?isForced=${isForced}`).then((response) => response.json()),
    callServer("/api/status").then((response) => response.json())
  ]);
  const published = version.publishedVersion ? ` Publicada: ${version.publishedVersion}.` : "";
  getElement("versionText").textContent =
    `Instalada: ${version.installedVersion}, con yt-dlp ${server.ytDlpVersion ?? "sin responder"}.${published}`;
  getElement("notesBlock").hidden = !version.notes;
  getElement("notesText").textContent = version.notes;
  if (version.error) {
    showMessage(getElement("versionMessage"), version.error, "error");
  } else {
    showMessage(
      getElement("versionMessage"),
      version.hasUpdate ? "Hay una versión nueva." : "El servidor está al día. Actualizar solo renovaría yt-dlp."
    );
  }
}

// Cada parte muestra su fallo: sin GitHub tambien se puede actualizar.
function openUpdateSection() {
  refreshUpdate().catch((error) => showMessage(getElement("updateMessage"), error.message, "error"));
  refreshVersion().catch((error) => showMessage(getElement("versionMessage"), error.message, "error"));
}

async function checkVersion() {
  const button = getElement("checkVersionButton");
  button.disabled = true;
  showMessage(getElement("versionMessage"), "Un momento...");
  try {
    await refreshVersion(true);
  } catch (error) {
    showMessage(getElement("versionMessage"), error.message, "error");
  } finally {
    button.disabled = false;
  }
}

async function startUpdate() {
  const button = getElement("updateButton");
  button.disabled = true;
  try {
    const { jobs } = await (await callServer("/api/jobs")).json();
    // Al arrancar, el servidor borra todos los videos, tambien los que ya estan listos.
    const lostCount = jobs.filter((job) => job.status !== "error").length;
    const warning = lostCount > 0 ? ` Se perderán los videos que hay en el servidor: ${lostCount}.` : "";
    if (!confirm(`¿Actualizar el servidor? Se reiniciará.${warning}`)) {
      button.disabled = false;
      return;
    }
    updateInfo = await (await callServer("/api/update", "POST")).json();
    renderUpdate();
  } catch (error) {
    button.disabled = false;
    showMessage(getElement("updateMessage"), error.message, "error");
  }
}

// --- Arranque ---

function showSection(selectedTab) {
  for (const tab of document.querySelectorAll(".tab")) {
    const isSelected = tab === selectedTab;
    tab.setAttribute("aria-pressed", String(isSelected));
    getElement(tab.dataset.section).hidden = !isSelected;
  }
}

getElement("loginForm").addEventListener("submit", login);
getElement("logoutButton").addEventListener("click", () => showLogin());
getElement("clearButton").addEventListener("click", clearJobs);
getElement("limitsForm").addEventListener("submit", saveLimits);
getElement("resetLimitsButton").addEventListener("click", resetLimits);
getElement("certificateForm").addEventListener("submit", issueCertificate);
getElement("downloadButton").addEventListener("click", downloadCertificate);
getElement("testButton").addEventListener("click", testCertificate);
getElement("activeButton").addEventListener("click", toggleHttps);
getElement("extensionForm").addEventListener("submit", saveExtension);
getElement("testExtensionButton").addEventListener("click", testExtension);
document.querySelector('[data-section="extensionSection"]').addEventListener("click", refreshExtension);
getElement("checkVersionButton").addEventListener("click", checkVersion);
getElement("updateButton").addEventListener("click", startUpdate);
document.querySelector('[data-section="updateSection"]').addEventListener("click", openUpdateSection);
for (const tab of document.querySelectorAll(".tab")) {
  tab.addEventListener("click", () => showSection(tab));
}

setInterval(() => {
  if (document.hidden || getElement("panel").hidden) {
    return;
  }
  if (isUpdating()) {
    // Durante el reinicio el servidor no responde. Se sigue preguntando hasta que vuelva.
    refreshUpdate().catch(() => {});
    return;
  }
  refreshJobs().catch((error) => showMessage(getElement("jobsMessage"), error.message, "error"));
}, refreshMs);

if (sessionStorage.getItem(tokenKey)) {
  openPanel().catch((error) => showLogin(error.message));
} else {
  showLogin();
}
