"""Autenticacion: token de la API, tickets de descarga y limite de peticiones."""

import hashlib
import hmac
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable

bearerPrefix = "Bearer "
# Un ticket al que le queda menos de esto se sustituye: podria caducar por el camino.
ticketRenewMarginSeconds = 20


def isValidAuthorization(authorizationHeader: str | None, apiToken: str) -> bool:
    """Comprueba la cabecera Authorization en tiempo constante.

    Args:
        authorizationHeader: Valor de la cabecera, o None si falta.
        apiToken: Token configurado.

    Returns:
        True si la cabecera contiene el token correcto.
    """
    if not apiToken or not authorizationHeader or not authorizationHeader.startswith(bearerPrefix):
        return False
    receivedToken = authorizationHeader.removeprefix(bearerPrefix)
    # En bytes: compare_digest falla con cadenas que no sean ASCII.
    return hmac.compare_digest(receivedToken.encode("utf-8"), apiToken.encode("utf-8"))


class TicketManager:
    """Emite y consume tickets de descarga firmados, de un solo uso y de vida corta.

    chrome.downloads abre la URL del archivo sin la cabecera Authorization, asi que el
    permiso viaja en la URL. Por eso el ticket vale una vez, caduca pronto y solo sirve
    para un trabajo.
    """

    def __init__(self, ttlSeconds: int, clock: Callable[[], float] = time.time) -> None:
        """Crea el gestor.

        Args:
            ttlSeconds: Validez de cada ticket.
            clock: Reloj, sustituible en los tests.
        """
        self.ttlSeconds = ttlSeconds
        self.clock = clock
        # Clave por proceso: los trabajos tampoco sobreviven a un reinicio.
        self.signingKey = secrets.token_bytes(32)
        self.activeTickets: dict[str, tuple[str, int]] = {}
        self.lock = threading.Lock()

    def issue(self, jobId: str) -> str:
        """Devuelve el ticket vigente de un trabajo, o crea uno si no hay.

        Solo hay un ticket valido por trabajo: el cliente consulta el estado cada poco y
        cada consulta no debe dejar otro permiso en circulacion.

        Args:
            jobId: Trabajo al que da acceso.

        Returns:
            Ticket con la forma "caducidad.nonce.firma".
        """
        now = self.clock()
        with self.lock:
            nonce, expiresAt = self.activeTickets.get(jobId, ("", 0))
            if expiresAt - now < min(ticketRenewMarginSeconds, self.ttlSeconds / 2):
                nonce, expiresAt = secrets.token_urlsafe(16), int(now + self.ttlSeconds)
                self.activeTickets[jobId] = (nonce, expiresAt)
        return f"{expiresAt}.{nonce}.{self.sign(jobId, nonce, expiresAt)}"

    def consume(self, jobId: str, ticket: str) -> bool:
        """Valida un ticket y lo invalida en la misma operacion.

        Args:
            jobId: Trabajo que se quiere descargar.
            ticket: Ticket recibido.

        Returns:
            True si el ticket era valido. La siguiente llamada con el devolvera False.
        """
        ticketParts = ticket.split(".")
        if len(ticketParts) != 3 or not (ticketParts[0].isascii() and ticketParts[0].isdigit()):
            return False
        expiresText, nonce, signature = ticketParts
        # Una cifra enorme haria fallar la conversion a entero.
        if len(expiresText) > 12:
            return False
        expiresAt = int(expiresText)
        expectedSignature = self.sign(jobId, nonce, expiresAt)
        if not hmac.compare_digest(signature.encode("utf-8"), expectedSignature.encode("utf-8")):
            return False
        # Comprobar y borrar bajo el mismo lock impide que dos peticiones simultaneas lo usen.
        with self.lock:
            if self.clock() >= expiresAt or self.activeTickets.get(jobId) != (nonce, expiresAt):
                return False
            del self.activeTickets[jobId]
        return True

    def revoke(self, jobId: str) -> None:
        """Invalida el ticket de un trabajo, si lo tiene.

        Args:
            jobId: Trabajo eliminado.
        """
        with self.lock:
            self.activeTickets.pop(jobId, None)

    def sign(self, jobId: str, nonce: str, expiresAt: int) -> str:
        """Firma los datos de un ticket con HMAC-SHA256.

        Args:
            jobId: Trabajo al que da acceso.
            nonce: Valor aleatorio del ticket.
            expiresAt: Instante de caducidad.

        Returns:
            Firma en hexadecimal.
        """
        payload = f"{jobId}.{nonce}.{expiresAt}".encode("utf-8")
        return hmac.new(self.signingKey, payload, hashlib.sha256).hexdigest()


class RateLimiter:
    """Limite de peticiones por clave con ventana deslizante, en memoria."""

    def __init__(
        self,
        maxRequests: int,
        windowSeconds: float = 60,
        clock: Callable[[], float] = time.monotonic,
        maxKeys: int = 10000,
    ) -> None:
        """Crea el limitador.

        Args:
            maxRequests: Peticiones admitidas por ventana.
            windowSeconds: Duracion de la ventana.
            clock: Reloj, sustituible en los tests.
            maxKeys: Claves que se recuerdan, para acotar la memoria.
        """
        self.maxRequests = maxRequests
        self.windowSeconds = windowSeconds
        self.clock = clock
        self.maxKeys = maxKeys
        self.requestTimes: dict[str, deque[float]] = {}
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Registra una peticion y dice si cabe en el limite.

        Args:
            key: Identificador de quien hace la peticion.

        Returns:
            False si se ha superado el limite.
        """
        with self.lock:
            times = self.getRecentTimes(key)
            if len(times) >= self.maxRequests:
                return False
            times.append(self.clock())
            return True

    def isBlocked(self, key: str) -> bool:
        """Dice si una clave ha agotado su limite, sin registrar nada.

        Args:
            key: Identificador de quien hace la peticion.

        Returns:
            True si la siguiente peticion se rechazaria.
        """
        with self.lock:
            return key in self.requestTimes and len(self.getRecentTimes(key)) >= self.maxRequests

    def getRecentTimes(self, key: str) -> deque[float]:
        """Devuelve las peticiones de una clave dentro de la ventana. Requiere el lock.

        Args:
            key: Identificador de quien hace la peticion.

        Returns:
            Cola con los instantes de cada peticion, sin los caducados.
        """
        oldestAllowed = self.clock() - self.windowSeconds
        if key not in self.requestTimes and len(self.requestTimes) >= self.maxKeys:
            self.requestTimes = {
                knownKey: times for knownKey, times in self.requestTimes.items() if times and times[-1] > oldestAllowed
            }
        times = self.requestTimes.setdefault(key, deque())
        while times and times[0] <= oldestAllowed:
            times.popleft()
        return times
