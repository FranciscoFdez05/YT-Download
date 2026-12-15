// Pagina de opciones: URL del servidor, token y calidad.

const optionsForm = document.getElementById("optionsForm");
const serverUrlInput = document.getElementById("serverUrl");
const tokenInput = document.getElementById("token");
const qualitySelect = document.getElementById("quality");
const testButton = document.getElementById("testButton");
const resultMessage = document.getElementById("resultMessage");

const bytesPerGigabyte = 1024 ** 3;

function showResult(text, kind = "") {
  resultMessage.textContent = text;
  resultMessage.className = kind;
}

// Devuelve los datos del formulario, o null tras explicar que falta.
function readForm() {
  const enteredUrl = serverUrlInput.value.trim();
  const token = tokenInput.value.trim();
  const parsedUrl = URL.canParse(enteredUrl) ? new URL(enteredUrl) : null;

  if (!parsedUrl || !["http:", "https:"].includes(parsedUrl.protocol)) {
    showResult("Escribe la URL completa, con http:// o https:// y el puerto.", "error");
    return null;
  }
  // Una cabecera HTTP no admite otros caracteres: la peticion fallaria sin explicar por que.
  if (!/^[\x21-\x7e]+$/.test(token)) {
    showResult("Pega el token que mostró ./docker-setup.", "error");
    return null;
  }
  // Solo el origen: las rutas las pone la extension.
  return { serverUrl: parsedUrl.origin, token, quality: qualitySelect.value };
}

// Los permisos no distinguen puertos, asi que se pide el del servidor entero.
function getPermissionPattern(serverUrl) {
  const { protocol, hostname } = new URL(serverUrl);
  return `${protocol}//${hostname}/*`;
}

// Chrome solo muestra la peticion de permiso como respuesta directa a un clic: hay que
// llamarla antes de cualquier otro await.
async function requestPermission(serverUrl) {
  const isGranted = await chrome.permissions.request({ origins: [getPermissionPattern(serverUrl)] });
  if (!isGranted) {
    showResult("Sin ese permiso la extensión no puede conectar con el servidor.", "error");
  }
  return isGranted;
}

async function saveOptions(event) {
  event.preventDefault();
  const formData = readForm();
  if (!formData || !(await requestPermission(formData.serverUrl))) {
    return;
  }

  const { serverUrl: previousUrl } = await chrome.storage.local.get("serverUrl");
  await chrome.storage.local.set(formData);
  serverUrlInput.value = formData.serverUrl;
  if (previousUrl && getPermissionPattern(previousUrl) !== getPermissionPattern(formData.serverUrl)) {
    await chrome.permissions.remove({ origins: [getPermissionPattern(previousUrl)] });
  }
  showResult("Opciones guardadas.", "success");
}

async function testConnection() {
  const formData = readForm();
  if (!formData || !(await requestPermission(formData.serverUrl))) {
    return;
  }

  testButton.disabled = true;
  showResult("Conectando...");
  try {
    const result = await chrome.runtime.sendMessage({ type: "testConnection", ...formData });
    if (!result.ok) {
      showResult(result.error, "error");
    } else if (!result.ytDlpVersion) {
      showResult("El servidor responde, pero yt-dlp no funciona. Ejecuta ./docker-update.sh.", "error");
    } else {
      const freeGigabytes = (result.freeBytes / bytesPerGigabyte).toFixed(1);
      showResult(
        `Conexión correcta. Servidor ${result.version}, yt-dlp ${result.ytDlpVersion}, ${freeGigabytes} GB libres.`,
        "success"
      );
    }
  } finally {
    testButton.disabled = false;
  }
}

async function loadOptions() {
  const { serverUrl = "", token = "", quality = "best" } = await chrome.storage.local.get([
    "serverUrl",
    "token",
    "quality"
  ]);
  serverUrlInput.value = serverUrl;
  tokenInput.value = token;
  qualitySelect.value = quality;
}

optionsForm.addEventListener("submit", saveOptions);
testButton.addEventListener("click", testConnection);
loadOptions();
