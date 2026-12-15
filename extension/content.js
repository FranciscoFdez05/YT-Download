// Content script: añade la fila "Descargar video" al menu de tres puntos de YouTube.

// Selectores de YouTube. Si YouTube cambia el DOM, este es el unico bloque que hay que revisar.
const youtubeSelectors = {
  // Botones de tres puntos. Los ">" evitan Compartir o Guardar, que abren otros paneles.
  menuButton: [
    "ytd-menu-renderer > yt-icon-button",
    "ytd-menu-renderer > yt-button-shape",
    "yt-lockup-metadata-view-model button-view-model",
    "ytm-shorts-lockup-view-model button",
    "ytd-shorts-player-controls button-view-model",
    "button[aria-label='Más acciones']",
    "button[aria-label='Menú de acciones']",
    "button[aria-label='More actions']",
    "button[aria-label='Action menu']"
  ].join(","),
  // Tarjetas: inicio, busqueda, recomendados, listas y Shorts.
  videoCard: [
    "yt-lockup-view-model",
    "ytm-shorts-lockup-view-model",
    "ytd-rich-item-renderer",
    "ytd-video-renderer",
    "ytd-compact-video-renderer",
    "ytd-grid-video-renderer",
    "ytd-playlist-video-renderer",
    "ytd-playlist-panel-video-renderer",
    "ytd-reel-item-renderer"
  ].join(","),
  videoLink: "a[href*='/watch?v='], a[href*='/shorts/']",
  // Tarjetas que representan una lista o un mix, no un video.
  collectionCard: "yt-lockup-view-model",
  collectionLink: "a[href*='/playlist?list='], a[href*='start_radio=1']",
  // Zonas cuyo menu se refiere al video de la URL actual.
  currentVideoArea: "ytd-watch-metadata, ytd-shorts-player-controls, ytd-reel-video-renderer",
  // Los comentarios tienen tres puntos propios que no se refieren al video.
  excludedArea: "ytd-comments, ytd-comment-thread-renderer, ytd-comment-view-model",
  // Menu clasico y menu nuevo. YouTube mezcla filas nuevas dentro del menu clasico.
  menuPopup: "ytd-menu-popup-renderer, yt-sheet-view-model",
  menuRow: [
    "ytd-menu-service-item-renderer",
    "ytd-menu-navigation-item-renderer",
    "ytd-menu-service-item-download-renderer",
    "ytd-toggle-menu-service-item-renderer",
    "yt-list-item-view-model"
  ].join(","),
  rowIcon: "yt-icon, [role='img'], svg",
  rowText: "yt-formatted-string, [role='text']"
};

const rowClassName = "ytDlpMenuRow";
const rowLabel = "Descargar video";
const downloadMessageType = "downloadVideo";
const checkStatusMessageType = "checkStatus";
const videoIdPattern = /^[A-Za-z0-9_-]{11}$/;
const svgNamespace = "http://www.w3.org/2000/svg";
const downloadIconPath = "M11 3h2v9.6l3.3-3.3 1.4 1.4L12 16.4l-5.7-5.7 1.4-1.4 3.3 3.3V3ZM4 19h16v2H4v-2Z";

// Margen para que YouTube cree y pinte el menu. Despues se deja de observar el DOM.
const menuWatchMs = 10000;
const successToastMs = 6000;
const errorToastMs = 10000;
const statusIntervalMs = 1500;
// Consultas fallidas seguidas antes de rendirse: con el tiempo de espera, algo mas de un minuto.
const maxFailedChecks = 5;

// URL del video cuyo menu se esta abriendo, o null si el ultimo clic fue en otra cosa.
let pendingVideoUrl = null;
let menuWatchTimer = null;

// --- Localizacion del video ---

function buildCanonicalUrl(href) {
  if (!URL.canParse(href, location.origin)) {
    return null;
  }
  const parsedUrl = new URL(href, location.origin);
  const shortsMatch = parsedUrl.pathname.match(/^\/shorts\/([^/]+)/);
  const videoId = shortsMatch ? shortsMatch[1] : parsedUrl.searchParams.get("v");
  return videoIdPattern.test(videoId ?? "") ? `https://www.youtube.com/watch?v=${videoId}` : null;
}

// Respaldo por si YouTube estrena una etiqueta de tarjeta: sube desde el boton hasta el primer
// contenedor con enlaces a videos. Si hay varios videos distintos no se puede saber cual es.
function findNearestVideoUrl(menuButton) {
  let container = menuButton.parentElement;
  while (container && !container.querySelector(youtubeSelectors.videoLink)) {
    container = container.parentElement;
  }
  if (!container || container.querySelector(youtubeSelectors.collectionLink)) {
    return null;
  }
  const videoLinks = [...container.querySelectorAll(youtubeSelectors.videoLink)];
  const videoUrls = new Set(videoLinks.map((videoLink) => buildCanonicalUrl(videoLink.href)));
  return videoUrls.size === 1 ? [...videoUrls][0] : null;
}

function findVideoUrl(menuButton) {
  if (menuButton.closest(youtubeSelectors.excludedArea)) {
    return null;
  }

  const videoCard = menuButton.closest(youtubeSelectors.videoCard);
  if (videoCard) {
    const isCollection = videoCard.matches(youtubeSelectors.collectionCard)
      && videoCard.querySelector(youtubeSelectors.collectionLink);
    const videoLink = videoCard.querySelector(youtubeSelectors.videoLink);
    return videoLink && !isCollection ? buildCanonicalUrl(videoLink.href) : null;
  }

  if (menuButton.closest(youtubeSelectors.currentVideoArea)) {
    return buildCanonicalUrl(location.href);
  }
  return findNearestVideoUrl(menuButton);
}

// --- Fila del menu ---

function isVisible(element) {
  return element.offsetHeight > 0;
}

function createDownloadIcon() {
  const iconElement = document.createElementNS(svgNamespace, "svg");
  iconElement.setAttribute("viewBox", "0 0 24 24");
  iconElement.setAttribute("aria-hidden", "true");
  const pathElement = document.createElementNS(svgNamespace, "path");
  pathElement.setAttribute("d", downloadIconPath);
  iconElement.append(pathElement);
  return iconElement;
}

// Se copian medidas y tipografia en vez de usar cloneNode: las filas clasicas son componentes
// Polymer que dependen de datos internos que cloneNode no copia.
function copyRowStyle(referenceRow, downloadRow) {
  const referenceIcon = referenceRow.querySelector(youtubeSelectors.rowIcon);
  const referenceText = referenceRow.querySelector(youtubeSelectors.rowText);
  const rowRect = referenceRow.getBoundingClientRect();
  const iconRect = referenceIcon?.getBoundingClientRect();
  const textRect = referenceText?.getBoundingClientRect();
  const textStyle = getComputedStyle(referenceText ?? referenceRow);

  downloadRow.style.height = `${rowRect.height}px`;
  for (const propertyName of ["color", "fontFamily", "fontSize", "fontWeight", "lineHeight", "letterSpacing"]) {
    downloadRow.style[propertyName] = textStyle[propertyName];
  }
  if (iconRect?.width && textRect?.width) {
    downloadRow.style.paddingLeft = `${iconRect.left - rowRect.left}px`;
    downloadRow.style.gap = `${textRect.left - iconRect.right}px`;
    downloadRow.style.setProperty("--ytDlpIconSize", `${iconRect.width}px`);
  }
}

function createDownloadRow(referenceRow, videoUrl) {
  const downloadRow = document.createElement("div");
  downloadRow.className = rowClassName;
  downloadRow.setAttribute("role", "menuitem");
  downloadRow.tabIndex = 0;

  const labelElement = document.createElement("span");
  labelElement.textContent = rowLabel;
  downloadRow.append(createDownloadIcon(), labelElement);
  copyRowStyle(referenceRow, downloadRow);

  const activateRow = (event) => {
    // YouTube no debe procesar la activacion de una fila que no conoce.
    event.preventDefault();
    event.stopPropagation();
    closeMenu();
    requestDownload(videoUrl);
  };
  downloadRow.addEventListener("click", activateRow);
  downloadRow.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      activateRow(event);
    }
  });
  return downloadRow;
}

function removeDownloadRows() {
  document.querySelectorAll(`.${rowClassName}`).forEach((downloadRow) => downloadRow.remove());
}

function closeMenu() {
  // YouTube cierra sus menus al detectar un clic fuera de ellos, pero lo ignora si llega
  // mientras todavia se procesa el clic en la fila: por eso se aplaza.
  setTimeout(() => document.body.click(), 0);
}

function injectDownloadRow() {
  const menuPopup = [...document.querySelectorAll(youtubeSelectors.menuPopup)].find(isVisible);
  if (!menuPopup || menuPopup.querySelector(`.${rowClassName}`)) {
    return;
  }

  // Puede haber filas ocultas o con subtitulo: la visible mas baja es la fila normal.
  const visibleRows = [...menuPopup.querySelectorAll(youtubeSelectors.menuRow)].filter(isVisible);
  if (visibleRows.length === 0) {
    return;
  }
  const referenceRow = visibleRows.reduce((lowestRow, menuRow) =>
    menuRow.offsetHeight < lowestRow.offsetHeight ? menuRow : lowestRow);

  visibleRows.at(-1).parentElement.append(createDownloadRow(referenceRow, pendingVideoUrl));
  // YouTube fija el tamaño del menu al abrirlo: este evento le obliga a recalcularlo.
  window.dispatchEvent(new Event("resize"));
}

// --- Deteccion de la apertura del menu ---

const menuObserver = new MutationObserver(injectDownloadRow);

function stopMenuWatch() {
  clearTimeout(menuWatchTimer);
  menuObserver.disconnect();
  pendingVideoUrl = null;
}

function startMenuWatch(videoUrl) {
  pendingVideoUrl = videoUrl;
  menuObserver.observe(document.documentElement, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["style", "hidden", "aria-hidden"]
  });
  menuWatchTimer = setTimeout(stopMenuWatch, menuWatchMs);
}

function handleDocumentClick(event) {
  // Cualquier clic invalida el contexto anterior: asi la fila no aparece en menus ajenos.
  stopMenuWatch();
  const clickedElement = event.target instanceof Element ? event.target : null;
  if (!clickedElement || clickedElement.closest(youtubeSelectors.menuPopup)) {
    return;
  }

  // YouTube reutiliza el mismo menu para todo: la fila anterior apuntaria a otro video.
  removeDownloadRows();
  const menuButton = clickedElement.closest(youtubeSelectors.menuButton);
  const videoUrl = menuButton ? findVideoUrl(menuButton) : null;
  if (videoUrl) {
    startMenuWatch(videoUrl);
  }
}

// --- Avisos ---

function getToastContainer() {
  const existingContainer = document.getElementById("ytDlpToastContainer");
  if (existingContainer) {
    return existingContainer;
  }
  const toastContainer = document.createElement("div");
  toastContainer.id = "ytDlpToastContainer";
  toastContainer.setAttribute("role", "status");
  document.body.append(toastContainer);
  return toastContainer;
}

function showToast(text) {
  const toastElement = document.createElement("div");
  toastElement.className = "ytDlpToast";
  toastElement.textContent = text;
  getToastContainer().append(toastElement);
  return toastElement;
}

function finishToast(toastElement, text, isError = false) {
  toastElement.textContent = text;
  toastElement.classList.toggle("ytDlpToastError", isError);
  setTimeout(() => toastElement.remove(), isError ? errorToastMs : successToastMs);
}

// --- Comunicacion con background.js ---

function wait(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

// Envia un mensaje y devuelve siempre una respuesta con la forma { ok, error, ... }.
async function sendToBackground(message) {
  try {
    const response = await chrome.runtime.sendMessage(message);
    return response ?? { ok: false, error: "La extensión no ha respondido.", isTemporary: true };
  } catch (error) {
    console.error("YT-Download:", error.message);
    // Sin runtime.id, la extension se recargo o actualizo con esta pestaña abierta.
    return chrome.runtime?.id
      ? { ok: false, error: "La extensión no ha respondido.", isTemporary: true }
      : { ok: false, error: "La extensión se ha actualizado. Recarga la página e inténtalo de nuevo." };
  }
}

function getStatusText({ status, percent }) {
  const roundedPercent = Math.floor(percent ?? 0);
  switch (status) {
    case "queued":
      return "En cola...";
    case "downloading":
      return `Descargando ${roundedPercent}%`;
    case "merging":
      return "Procesando...";
    case "transferring":
      return `Guardando en tu PC ${roundedPercent}%`;
    default:
      return "Descargando...";
  }
}

// Sigue un trabajo hasta que el archivo esta en el PC. La pregunta se hace desde aqui porque
// cada mensaje mantiene despierto el service worker, que no puede usar temporizadores.
async function followJob(jobId, toastElement) {
  let failedChecks = 0;
  while (true) {
    await wait(statusIntervalMs);
    const response = await sendToBackground({ type: checkStatusMessageType, jobId });
    if (response.ok && response.status === "completed") {
      finishToast(toastElement, response.title ? `Descarga completada: ${response.title}` : "Descarga completada");
      return;
    }
    if (response.ok) {
      failedChecks = 0;
      toastElement.textContent = getStatusText(response);
      continue;
    }
    // Un corte de red breve no significa que la descarga haya fallado.
    failedChecks += 1;
    if (!response.isTemporary || failedChecks >= maxFailedChecks) {
      finishToast(toastElement, response.error, true);
      return;
    }
  }
}

async function requestDownload(videoUrl) {
  const toastElement = showToast("Enviando al servidor...");
  const response = await sendToBackground({ type: downloadMessageType, url: videoUrl });
  if (!response.ok) {
    finishToast(toastElement, response.error, true);
    return;
  }
  toastElement.textContent = "En cola...";
  await followJob(response.jobId, toastElement);
}

// En fase de captura para ejecutarse antes que los manejadores de YouTube.
document.addEventListener("click", handleDocumentClick, true);
