// Pagina de opciones: donde se descarga (la app o un servidor) y con que calidad.

const optionsForm = document.getElementById("optionsForm");
const serverUrlInput = document.getElementById("serverUrl");
const tokenInput = document.getElementById("token");
const qualitySelect = document.getElementById("quality");
const modeInputs = [...document.querySelectorAll("input[name='mode']")];
const appSection = document.getElementById("appSection");
const appSteps = document.getElementById("appSteps");
const appLink = document.getElementById("appLink");
const platformHint = document.getElementById("platformHint");
const autostartRow = document.getElementById("autostartRow");
const autostartInput = document.getElementById("autostart");
const serverSection = document.getElementById("serverSection");
const saveButton = document.getElementById("saveButton");
const testButton = document.getElementById("testButton");
const resultMessage = document.getElementById("resultMessage");

const bytesPerGigabyte = 1024 ** 3;
const releasesUrl = "https://github.com/FranciscoFdez05/YT-Download/releases/download";
// Arquitecturas de Chrome y su nombre en los archivos de la release.
const installerArchitectures = { "x86-64": "x64", "x86-32": "x86", arm64: "arm64" };

// Si la configuracion guardada es la de la app.
let isAppConnected = false;

function showResult(text, kind = "") {
  resultMessage.textContent = text;
  resultMessage.className = kind;
}

function isAppMode() {
  return modeInputs.find((modeInput) => modeInput.checked)?.value === "app";
}

function setMode(mode) {
  for (const modeInput of modeInputs) {
    modeInput.checked = modeInput.value === mode;
  }
  renderMode();
}

function renderMode() {
  const isApp = isAppMode();
  appSection.hidden = !isApp;
  serverSection.hidden = isApp;
  appSteps.hidden = isAppConnected;
  autostartRow.hidden = !isAppConnected;
  // Al conectar con la app ya se comprueba que responde.
  testButton.hidden = isApp;
  saveButton.textContent = isApp && !isAppConnected ? "Conectar con la app" : "Guardar";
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
    showResult("Sin ese permiso la extensión no puede conectar.", "error");
  }
  return isGranted;
}

// Tambien al guardar solo la calidad: si la app se ha reinstalado, asi recupera la conexion.
async function saveAppOptions() {
  if (!(await requestPermission(appUrl))) {
    return;
  }
  saveButton.disabled = true;
  showResult("Conectando...");
  try {
    const result = await chrome.runtime.sendMessage({ type: "connectApp" });
    if (!result.ok) {
      showResult(result.error, "error");
      return;
    }
    await saveSettings({ serverUrl: appUrl, token: result.token, quality: qualitySelect.value });
    isAppConnected = true;
    renderMode();
    await showAppStatus();
  } finally {
    saveButton.disabled = false;
  }
}

async function showAppStatus() {
  const status = await chrome.runtime.sendMessage({ type: "getAppStatus" });
  autostartInput.disabled = !status.ok;
  if (!status.ok) {
    // Con la app sin responder, vuelve a hacer falta saber como conseguirla.
    appSteps.hidden = false;
    showResult(status.error, "error");
    return;
  }
  autostartInput.checked = status.isAutostartEnabled;
  if (status.ytDlpVersion) {
    showResult(`Conectada. App ${status.version}, yt-dlp ${status.ytDlpVersion}.`, "success");
  } else if (status.componentsError) {
    showResult(status.componentsError, "error");
  } else {
    showResult("Conectada. La app está descargando lo que necesita: ya puedes pedir videos.", "success");
  }
}

async function changeAutostart() {
  autostartInput.disabled = true;
  const isEnabled = autostartInput.checked;
  const result = await chrome.runtime.sendMessage({ type: "setAppAutostart", isEnabled });
  autostartInput.disabled = false;
  autostartInput.checked = result.ok ? result.isAutostartEnabled : !isEnabled;
  if (!result.ok) {
    showResult(result.error, "error");
  } else {
    showResult(isEnabled ? "La app se abrirá al iniciar Windows." : "La app ya no se abrirá con Windows.", "success");
  }
}

async function saveOptions(event) {
  event.preventDefault();
  if (isAppMode()) {
    await saveAppOptions();
    return;
  }
  const formData = readForm();
  if (!formData || !(await requestPermission(formData.serverUrl))) {
    return;
  }

  await saveSettings(formData);
  isAppConnected = false;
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
  const { serverUrl = "", token = "", quality = "best", previousServer } = await chrome.storage.local.get([
    "serverUrl",
    "token",
    "quality",
    "previousServer"
  ]);
  const { os, arch } = await chrome.runtime.getPlatformInfo();
  if (os === "win" && installerArchitectures[arch]) {
    // La app y la extension se publican juntas, con la misma version.
    const { version } = chrome.runtime.getManifest();
    appLink.href = `${releasesUrl}/v${version}/YT-Download-${version}-win-${installerArchitectures[arch]}-setup.exe`;
  }
  isAppConnected = serverUrl === appUrl;
  const savedServer = isAppConnected ? previousServer : { serverUrl, token };
  serverUrlInput.value = savedServer?.serverUrl ?? "";
  tokenInput.value = savedServer?.token ?? "";
  qualitySelect.value = quality;
  platformHint.hidden = os === "win";
  setMode(isAppConnected || (!serverUrl && os === "win") ? "app" : "server");
  if (isAppConnected) {
    await showAppStatus();
  }
  await loadPendingSettings();
}

// Cambios del panel que necesitan un permiso: solo se puede pedir aqui, al pulsar Guardar.
async function loadPendingSettings() {
  const { pendingSettings } = await chrome.storage.session.get("pendingSettings");
  if (!pendingSettings) {
    return;
  }
  await chrome.storage.session.remove("pendingSettings");
  setMode("server");
  serverUrlInput.value = pendingSettings.serverUrl;
  tokenInput.value = pendingSettings.token;
  qualitySelect.value = pendingSettings.quality;
  showResult("Datos recibidos del panel. Comprueba la URL y pulsa Guardar para aceptar el permiso.");
}

optionsForm.addEventListener("submit", saveOptions);
testButton.addEventListener("click", testConnection);
autostartInput.addEventListener("change", changeAutostart);
for (const modeInput of modeInputs) {
  modeInput.addEventListener("change", () => {
    showResult("");
    renderMode();
  });
}
// Si la pagina ya estaba abierta, Chrome la enfoca sin recargarla.
chrome.storage.session.onChanged.addListener(({ pendingSettings }) => {
  if (pendingSettings?.newValue) {
    loadPendingSettings();
  }
});
loadOptions();
