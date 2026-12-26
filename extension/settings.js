// Configuracion de la extension: validacion, permisos y guardado. La comparten la pagina de
// opciones y el service worker, que atiende los cambios hechos desde el panel del servidor.

const panelBridgeId = "panelBridge";
// La app para Windows. El puerto es fijo: esta en app/src/main.rs.
const appUrl = "http://127.0.0.1:5091";

/**
 * Valida los datos de un formulario.
 * @param {{serverUrl: string, token: string, quality: string}} input Lo escrito por el usuario.
 * @returns {{settings?: object, error?: string}} La configuracion lista para guardar, o que falta.
 */
function validateSettings({ serverUrl, token, quality }) {
  const enteredUrl = String(serverUrl ?? "").trim();
  const cleanToken = String(token ?? "").trim();
  const parsedUrl = URL.canParse(enteredUrl) ? new URL(enteredUrl) : null;

  if (!parsedUrl || !["http:", "https:"].includes(parsedUrl.protocol)) {
    return { error: "Escribe la URL completa, con http:// o https:// y el puerto." };
  }
  // Una cabecera HTTP no admite otros caracteres: la peticion fallaria sin explicar por que.
  if (!/^[\x21-\x7e]+$/.test(cleanToken)) {
    return { error: "Pega el token que mostró ./docker-setup." };
  }
  // Solo el origen: las rutas las pone la extension.
  return { settings: { serverUrl: parsedUrl.origin, token: cleanToken, quality } };
}

// Los permisos no distinguen puertos, asi que se pide el del servidor entero.
function getPermissionPattern(serverUrl) {
  const { protocol, hostname } = new URL(serverUrl);
  return `${protocol}//${hostname}/*`;
}

// HTTP y HTTPS a la vez: asi se puede cambiar de uno a otro desde el panel, donde Chrome no
// deja pedir permisos.
function getServerPatterns(serverUrl) {
  const { hostname } = new URL(serverUrl);
  return [`http://${hostname}/*`, `https://${hostname}/*`];
}

/**
 * Deja el puente con el panel activo solo en la pagina principal del servidor. La app no tiene
 * panel, asi que con ella se quita.
 * @param {string} serverUrl Origen del servidor.
 */
async function registerPanelBridge(serverUrl) {
  const { hostname } = new URL(serverUrl);
  const bridgeScript = {
    id: panelBridgeId,
    js: ["panelBridge.js"],
    matches: [`http://${hostname}/`, `https://${hostname}/`],
    runAt: "document_start",
    // Sin esto, el puente desaparece al cerrar el navegador.
    persistAcrossSessions: true
  };
  const registeredScripts = await chrome.scripting.getRegisteredContentScripts({ ids: [panelBridgeId] });
  if (serverUrl === appUrl) {
    if (registeredScripts.length > 0) {
      await chrome.scripting.unregisterContentScripts({ ids: [panelBridgeId] });
    }
  } else if (registeredScripts.length > 0) {
    await chrome.scripting.updateContentScripts([bridgeScript]);
  } else {
    await chrome.scripting.registerContentScripts([bridgeScript]);
  }
}

/**
 * Guarda una configuracion ya validada y retira los permisos del servidor anterior. Al pasar a la
 * app recuerda el servidor, para poder volver sin buscar otra vez el token.
 * @param {{serverUrl: string, token: string, quality: string}} settings Configuracion.
 */
async function saveSettings(settings) {
  const { serverUrl: previousUrl, token: previousToken } = await chrome.storage.local.get(["serverUrl", "token"]);
  if (previousUrl && previousUrl !== appUrl && settings.serverUrl === appUrl) {
    await chrome.storage.local.set({ previousServer: { serverUrl: previousUrl, token: previousToken } });
  }
  await chrome.storage.local.set(settings);
  await registerPanelBridge(settings.serverUrl);
  if (previousUrl && new URL(previousUrl).hostname !== new URL(settings.serverUrl).hostname) {
    await chrome.permissions.remove({ origins: getServerPatterns(previousUrl) });
  }
}
