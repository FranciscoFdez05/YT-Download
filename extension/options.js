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
  const { settings, error } = validateSettings({
    serverUrl: serverUrlInput.value,
    token: tokenInput.value,
    quality: qualitySelect.value
  });
  if (error) {
    showResult(error, "error");
    return null;
  }
  return settings;
}

// Chrome solo muestra la peticion de permiso como respuesta directa a un clic: hay que
// llamarla antes de cualquier otro await.
async function requestPermission(serverUrl) {
  const isGranted = await chrome.permissions.request({ origins: getServerPatterns(serverUrl) });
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

  await saveSettings(formData);
  serverUrlInput.value = formData.serverUrl;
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
  await loadPendingSettings();
}

// Cambios del panel que necesitan un permiso: solo se puede pedir aqui, al pulsar Guardar.
async function loadPendingSettings() {
  const { pendingSettings } = await chrome.storage.session.get("pendingSettings");
  if (!pendingSettings) {
    return;
  }
  await chrome.storage.session.remove("pendingSettings");
  serverUrlInput.value = pendingSettings.serverUrl;
  tokenInput.value = pendingSettings.token;
  qualitySelect.value = pendingSettings.quality;
  showResult("Datos recibidos del panel. Comprueba la URL y pulsa Guardar para aceptar el permiso.");
}

optionsForm.addEventListener("submit", saveOptions);
testButton.addEventListener("click", testConnection);
// Si la pagina ya estaba abierta, Chrome la enfoca sin recargarla.
chrome.storage.session.onChanged.addListener(({ pendingSettings }) => {
  if (pendingSettings?.newValue) {
    loadPendingSettings();
  }
});
loadOptions();
