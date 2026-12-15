"""Comunicacion con Caddy, que es quien termina el HTTPS.

Caddy esta siempre en marcha y se reconfigura en caliente por su API de administracion, que
solo es accesible en la red interna de Docker. Arrancarlo o reiniciarlo desde aqui exigiria
montar el socket de Docker, que equivale a ser root en el servidor.
"""

import json
import socket
import ssl
import urllib.error
import urllib.request
from datetime import UTC, datetime
from urllib.parse import urlsplit

# Puertos dentro del contenedor de Caddy. Los que se ven desde fuera los elige el .env.
internalHttpPort = 8080
internalHttpsPort = 8443
adminTimeoutSeconds = 10
connectTimeoutSeconds = 5

certificatePage = (
    "<!doctype html><html lang='es'><meta charset='utf-8'><title>Certificado correcto</title>"
    "<body style='font:18px/1.6 sans-serif;max-width:32em;margin:12vh auto;padding:0 1em'>"
    "<h1>El certificado funciona en este equipo</h1>"
    "<p>Si el navegador no ha mostrado ningún aviso, ya puedes cerrar esta pestaña y activar "
    "el HTTPS en el panel.</p></body></html>"
)


class ProxyError(Exception):
    """Caddy no responde o ha rechazado la configuracion, con un mensaje para el usuario."""


def buildCaddyfile(names: list[str], isActive: bool) -> str:
    """Genera la configuracion completa de Caddy.

    El puerto HTTP funciona siempre, tambien con el HTTPS activo: si el certificado deja de
    valer, por ahi se sigue entrando a arreglarlo.

    Args:
        names: Nombres e IP del certificado, ya validados. Sin ninguno solo hay HTTP, igual
            que en el Caddyfile.http con el que arranca Caddy.
        isActive: True si el puerto HTTPS lleva al servidor. False si solo muestra la pagina
            con la que se comprueba el certificado antes de activarlo.

    Returns:
        Configuracion en formato Caddyfile.
    """
    # Quien entra por IP no dice a que nombre llama, y dentro de Docker Caddy solo ve la IP
    # del contenedor. default_sni le indica que certificado entregar en ese caso.
    defaultName = next((name for name in names if isIpAddress(name)), names[0] if names else "")
    httpsOptions = f"""	auto_https disable_redirects
	skip_install_trust
	default_sni {defaultName}
	fallback_sni {defaultName}
	pki {{
		ca local {{
			name "YT-Download"
			root_cn "YT-Download CA"
			intermediate_cn "YT-Download CA intermedia"
		}}
	}}
"""
    globalOptions = httpsOptions if names else "	auto_https off\n"
    serverBlock = """	header -Server
	request_body {
		max_size 16KB
	}
	reverse_proxy web:8000
"""
    configuration = f"""{{
	admin :2019
{globalOptions}}}

http://:{internalHttpPort} {{
{serverBlock}}}
"""
    if not names:
        return configuration
    siteAddresses = ", ".join(f"https://{name}:{internalHttpsPort}" for name in names)
    testPage = f"""	header -Server
	header Content-Type "text/html; charset=utf-8"
	respond "{certificatePage}" 200
"""
    return f"""{configuration}
{siteAddresses} {{
	tls internal
{serverBlock if isActive else testPage}}}
"""


def isIpAddress(name: str) -> bool:
    """Dice si un nombre es una direccion IPv4.

    Args:
        name: Nombre de host o direccion.

    Returns:
        True si es una IPv4 completa.
    """
    try:
        # No ip_address: aqui no se admite IPv6, que en un Caddyfile va entre corchetes.
        return socket.inet_ntoa(socket.inet_aton(name)) == name
    except OSError:
        return False


class CaddyProxy:
    """Cliente de la API de administracion de Caddy."""

    def __init__(self, adminUrl: str, httpsPort: int = internalHttpsPort) -> None:
        """Crea el cliente.

        Args:
            adminUrl: Direccion de la API de administracion.
            httpsPort: Puerto en el que Caddy sirve el HTTPS, sustituible en los tests.
        """
        self.adminUrl = adminUrl
        self.hostName = urlsplit(adminUrl).hostname or ""
        self.httpsPort = httpsPort
        # Sin los proxies del entorno: Caddy esta en la red interna.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def load(self, caddyfile: str) -> None:
        """Cambia la configuracion en marcha.

        Caddy la valida antes: si no es correcta, sigue con la que tenia.

        Args:
            caddyfile: Configuracion completa.

        Raises:
            ProxyError: Si Caddy no responde o la rechaza.
        """
        self.callAdmin("/load", caddyfile.encode("utf-8"))

    def getRootCertificate(self) -> str:
        """Devuelve el certificado publico de la CA de Caddy.

        Returns:
            Certificado en PEM.

        Raises:
            ProxyError: Si Caddy no responde o aun no ha creado la CA.
        """
        try:
            rootCertificate = json.loads(self.callAdmin("/pki/ca/local"))["root_certificate"]
        except (ValueError, KeyError, TypeError) as error:
            raise ProxyError("Caddy todavía no ha creado su autoridad de certificación.") from error
        if not isinstance(rootCertificate, str) or not rootCertificate.strip():
            raise ProxyError("Caddy todavía no ha creado su autoridad de certificación.")
        return rootCertificate

    def isHttpsListening(self) -> bool:
        """Dice si el puerto HTTPS acepta conexiones."""
        try:
            with socket.create_connection((self.hostName, self.httpsPort), connectTimeoutSeconds):
                return True
        except OSError:
            return False

    def getCertificateExpiration(self, name: str) -> datetime:
        """Comprueba el certificado de un nombre igual que lo haria un navegador.

        Args:
            name: Nombre o IP por el que se entra.

        Returns:
            Fecha de caducidad. Caddy lo renueva solo antes de que llegue.

        Raises:
            ProxyError: Si no hay HTTPS o el certificado no sirve para ese nombre.
        """
        try:
            context = ssl.create_default_context(cadata=self.getRootCertificate())
            with (
                socket.create_connection((self.hostName, self.httpsPort), connectTimeoutSeconds) as connection,
                context.wrap_socket(connection, server_hostname=name) as secureConnection,
            ):
                certificate = secureConnection.getpeercert() or {}
            return datetime.fromtimestamp(ssl.cert_time_to_seconds(certificate["notAfter"]), UTC)
        except (OSError, ValueError, KeyError) as error:
            raise ProxyError(f"El certificado no es válido para {name}: {error}") from error

    def callAdmin(self, path: str, caddyfile: bytes | None = None) -> bytes:
        """Llama a la API de administracion.

        Args:
            path: Ruta.
            caddyfile: Configuracion que enviar. Sin ella se hace un GET.

        Returns:
            Cuerpo de la respuesta.

        Raises:
            ProxyError: Si no responde o devuelve un error.
        """
        request = urllib.request.Request(
            f"{self.adminUrl}{path}", data=caddyfile, headers={"Content-Type": "text/caddyfile"} if caddyfile else {}
        )
        try:
            with self.opener.open(request, timeout=adminTimeoutSeconds) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            with error:
                detail = error.read(400).decode("utf-8", "replace").strip()
            raise ProxyError(f"Caddy ha rechazado la operación ({error.code}): {detail}") from error
        except OSError as error:
            raise ProxyError("Caddy no responde. Comprueba que su contenedor está en marcha.") from error
