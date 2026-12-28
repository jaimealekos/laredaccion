"""Cliente HTTP para direcciones que vienen de terceros.

Bloquea destinos internos (SSRF): solo permite http/https en los puertos 80 y
443, comprueba que todas las direcciones resueltas sean públicas y conecta a la
dirección ya validada para que un DNS rebinding no cambie de destino. Las
redirecciones se siguen a mano (máximo cinco), validando cada salto, y el
cuerpo se lee en streaming con un tope de tamaño.

`LAREDACCION_ALLOW_PRIVATE_FETCH=1` permite leer medios de la red local, para
quien lo necesite; está apagado por defecto.
"""

import ipaddress
import os
import socket
import threading
import time
import zlib
from collections.abc import Callable, Sequence
from urllib.parse import urljoin, urlsplit

import httpcore
import httpx

DEFAULT_MAX_BYTES = 5 * 1024 * 1024
DEFAULT_TOTAL_TIMEOUT_S = 30.0
MAX_REDIRECTS = 5
ALLOWED_PORTS = frozenset({80, 443})
ALLOW_PRIVATE_ENV = "LAREDACCION_ALLOW_PRIVATE_FETCH"
SUPPORTED_ENCODINGS = frozenset({"gzip", "deflate", "identity"})
ACCEPT_ENCODING = "gzip, deflate, identity"

# Las pruebas y `discovery` reconocen un bloqueo por este prefijo.
BLOCKED_PREFIX = "destino no permitido"

Resolver = Callable[[str], Sequence[str]]

_PINS = threading.local()


class FetchError(Exception):
    """No se pudo descargar una dirección de terceros."""


class BlockedURL(FetchError):
    """El destino no cumple las reglas de red saliente."""


class ResponseTooLarge(FetchError):
    """El cuerpo de la respuesta pasa del tope permitido."""


class TooManyRedirects(FetchError):
    """La cadena de redirecciones pasa del máximo permitido."""


def default_resolver(host: str) -> list[str]:
    """Resuelve un nombre a sus direcciones IP, sin repetir y en orden."""
    addresses: list[str] = []
    for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM):
        address = info[4][0]
        if address not in addresses:
            addresses.append(address)
    return addresses


def _resolve_with_timeout(
    resolver: Resolver,
    host: str,
    timeout_s: float,
    timeout_message: str,
) -> list[str]:
    """Resuelve en un hilo y corta si se agota el plazo restante."""
    result: dict[str, object] = {}
    done = threading.Event()

    def run() -> None:
        try:
            result["addresses"] = list(resolver(host))
        except BaseException as exc:  # se propaga en el hilo llamante
            result["error"] = exc
        finally:
            done.set()

    thread = threading.Thread(
        target=run, name="netguard-dns", daemon=True
    )
    thread.start()
    if not done.wait(timeout_s):
        raise FetchError(timeout_message)
    if "error" in result:
        error = result["error"]
        if isinstance(error, BaseException):
            raise error
        raise FetchError(f"error al resolver {host}: {error}")
    addresses = result.get("addresses")
    if not isinstance(addresses, list):
        raise FetchError(f"{host} no devolvió direcciones")
    return addresses


def allow_private_from_env() -> bool:
    """Indica si el entorno pide permitir destinos de la red local."""
    return os.environ.get(ALLOW_PRIVATE_ENV) == "1"


def _address_problem(address: str) -> str | None:
    """Motivo por el que una dirección no es pública, o `None` si lo es."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return "dirección no válida"
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _address_problem(str(ip.ipv4_mapped))
    if ip.is_loopback:
        return "dirección de bucle local"
    if ip.is_link_local:
        return "dirección link-local"
    if ip.is_multicast:
        return "dirección multicast"
    if ip.is_unspecified:
        return "dirección no especificada"
    if ip.is_reserved:
        return "dirección reservada"
    if ip.is_private:
        return "dirección privada"
    if not ip.is_global:
        return "dirección no pública"
    return None


def _content_encodings(headers: httpx.Headers) -> list[str]:
    """Devuelve las codificaciones de contenido declaradas, en orden."""
    encodings: list[str] = []
    for name, value in headers.multi_items():
        if name.lower() != "content-encoding":
            continue
        for token in value.split(","):
            token = token.strip().lower()
            if token:
                encodings.append(token)
    return encodings


def _make_decompressor(encoding: str, sample: bytes):
    """Crea el descompresor acotado de `gzip` o `deflate`."""
    if encoding == "gzip":
        return zlib.decompressobj(16 + zlib.MAX_WBITS)
    if (
        len(sample) >= 2
        and sample[0] & 0x0F == 8
        and ((sample[0] << 8) + sample[1]) % 31 == 0
    ):
        return zlib.decompressobj(zlib.MAX_WBITS)
    return zlib.decompressobj(-zlib.MAX_WBITS)


def _host_ascii(url: str) -> str:
    """Valida esquema, host y puerto; devuelve el host en ASCII minúsculas."""
    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise BlockedURL(f"{BLOCKED_PREFIX}: esquema {scheme or 'vacío'}")
    host = (parsed.hostname or "").strip()
    if not host:
        raise BlockedURL(f"{BLOCKED_PREFIX}: URL sin host")
    try:
        port = parsed.port
    except ValueError:
        raise BlockedURL(f"{BLOCKED_PREFIX}: puerto no válido") from None
    if port is None:
        port = 443 if scheme == "https" else 80
    if port not in ALLOWED_PORTS:
        raise BlockedURL(f"{BLOCKED_PREFIX}: puerto {port}")
    try:
        return host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise BlockedURL(f"{BLOCKED_PREFIX}: nombre no válido") from None


def _validate(
    url: str,
    resolver: Resolver,
    allow_private: bool,
) -> None:
    """Comprueba que el destino es público, sin fijar la dirección.

    Se usa con proxy: la conexión la hace el proxy, pero el destino se valida
    aquí para que un proxy no pueda saltarse la protección SSRF.
    """
    host_ascii = _host_ascii(url)
    try:
        addresses = list(resolver(host_ascii))
    except (OSError, UnicodeError) as exc:
        if allow_private:
            return
        raise BlockedURL(
            f"{BLOCKED_PREFIX}: no se pudo resolver {host_ascii} ({exc})"
        ) from None
    if not addresses:
        if allow_private:
            return
        raise BlockedURL(f"{BLOCKED_PREFIX}: {host_ascii} sin direcciones")

    if not allow_private:
        for address in addresses:
            problem = _address_problem(address)
            if problem is not None:
                raise BlockedURL(f"{BLOCKED_PREFIX}: {problem}")


def _validate_and_pin(
    url: str,
    resolver: Resolver,
    allow_private: bool,
) -> None:
    """Comprueba la URL y fija la IP validada en el hilo actual."""
    host_ascii = _host_ascii(url)
    try:
        addresses = list(resolver(host_ascii))
    except (OSError, UnicodeError) as exc:
        if allow_private:
            _pin(host_ascii, host_ascii)
            return
        raise BlockedURL(
            f"{BLOCKED_PREFIX}: no se pudo resolver {host_ascii} ({exc})"
        ) from None
    if not addresses:
        if allow_private:
            _pin(host_ascii, host_ascii)
            return
        raise BlockedURL(f"{BLOCKED_PREFIX}: {host_ascii} sin direcciones")

    if not allow_private:
        for address in addresses:
            problem = _address_problem(address)
            if problem is not None:
                raise BlockedURL(f"{BLOCKED_PREFIX}: {problem}")

    _pin(host_ascii, addresses[0])


def _pin(host: str, address: str) -> None:
    pins = getattr(_PINS, "by_host", None)
    if pins is None:
        pins = {}
        _PINS.by_host = pins
    pins[host] = address


def _pinned(host: str) -> str | None:
    return getattr(_PINS, "by_host", {}).get(host)


class _PinnedBackend(httpcore.NetworkBackend):
    """Conecta a la IP fijada conservando el nombre para SNI y Host."""

    def __init__(self, inner: httpcore.NetworkBackend) -> None:
        self._inner = inner

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options=None,
    ):
        target = _pinned(host)
        if target is None:
            raise BlockedURL(
                f"{BLOCKED_PREFIX}: falta la dirección validada de {host}"
            )
        return self._inner.connect_tcp(
            target, port, timeout, local_address, socket_options
        )

    def connect_unix_socket(
        self, path: str, timeout: float | None = None, socket_options=None
    ):
        return self._inner.connect_unix_socket(path, timeout, socket_options)

    def sleep(self, seconds: float) -> None:
        self._inner.sleep(seconds)


class _PinnedTransport(httpx.HTTPTransport):
    """Transporte que pasa las conexiones por `_PinnedBackend`."""

    def __init__(self) -> None:
        self._pool = httpcore.ConnectionPool(
            ssl_context=httpx.create_ssl_context(),
            max_connections=20,
            max_keepalive_connections=10,
            keepalive_expiry=5.0,
            network_backend=_PinnedBackend(httpcore.SyncBackend()),
        )


class SafeClient:
    """Cliente con las mismas llamadas que `httpx.Client` para terceros."""

    def __init__(
        self,
        *,
        resolver: Resolver | None = None,
        max_bytes: int = DEFAULT_MAX_BYTES,
        total_timeout_s: float = DEFAULT_TOTAL_TIMEOUT_S,
        allow_private: bool | None = None,
        transport: httpx.BaseTransport | None = None,
        proxy: str | None = None,
        proxy_auth: tuple[str, str] | None = None,
    ) -> None:
        self._resolver = resolver or default_resolver
        self._max_bytes = max_bytes
        self._total_timeout_s = total_timeout_s
        self._allow_private = (
            allow_private_from_env() if allow_private is None else allow_private
        )
        self._proxied = proxy is not None
        client_kwargs: dict = {
            "follow_redirects": False,
            "trust_env": False,
        }
        if proxy is None:
            client_kwargs["transport"] = (
                transport if transport is not None else _PinnedTransport()
            )
        else:
            # El host del proxy puede ser privado (red interna); el destino sigue
            # validándose contra las reglas públicas antes de cada salto.
            if proxy_auth is not None:
                client_kwargs["proxy"] = httpx.Proxy(proxy, auth=proxy_auth)
            else:
                client_kwargs["proxy"] = proxy
            if transport is not None:
                # Con proxy, httpx monta su propio transporte y no usa
                # `transport`; un transporte inyectado (pruebas) debe cubrir
                # también la salida por el proxy.
                client_kwargs["mounts"] = {"all://": transport}
        self._client = httpx.Client(**client_kwargs)

    def get(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        follow_redirects: bool = True,
    ) -> httpx.Response:
        """Descarga una URL validando cada salto y el tamaño del cuerpo."""
        del timeout  # el plazo lo fija `total_timeout_s` para toda la cadena
        deadline = time.monotonic() + self._total_timeout_s
        _PINS.by_host = {}
        current = url
        redirects = 0
        request_headers = {
            name: value
            for name, value in (headers or {}).items()
            if name.lower() != "accept-encoding"
        }
        request_headers["Accept-Encoding"] = ACCEPT_ENCODING

        def resolve_before_deadline(host: str) -> list[str]:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise FetchError(self._deadline_message())
            return _resolve_with_timeout(
                self._resolver, host, remaining, self._deadline_message()
            )

        while True:
            if self._proxied:
                _validate(current, resolve_before_deadline, self._allow_private)
            else:
                _validate_and_pin(
                    current, resolve_before_deadline, self._allow_private
                )
            remaining = max(deadline - time.monotonic(), 0.001)
            with self._client.stream(
                "GET",
                current,
                headers=request_headers,
                timeout=remaining,
                follow_redirects=False,
            ) as response:
                if follow_redirects and response.is_redirect:
                    location = response.headers.get("location")
                    if location:
                        redirects += 1
                        if redirects > MAX_REDIRECTS:
                            raise TooManyRedirects(
                                f"la cadena pasa de {MAX_REDIRECTS} redirecciones"
                            )
                        current = urljoin(current, location)
                        continue
                body = self._read_limited(response, deadline)
                # El cuerpo ya viene descomprimido: sin quitar estas cabeceras,
                # httpx intentaría descomprimirlo otra vez.
                response_headers = [
                    (name, value)
                    for name, value in response.headers.multi_items()
                    if name.lower() not in ("content-encoding", "content-length")
                ]
                return httpx.Response(
                    status_code=response.status_code,
                    headers=response_headers,
                    content=body,
                    request=response.request,
                )

    def _read_limited(
        self, response: httpx.Response, deadline: float
    ) -> bytes:
        """Lee el cuerpo en streaming y corta si pasa de `max_bytes` o del plazo."""
        declared = response.headers.get("content-length")
        if declared is not None:
            try:
                if int(declared) > self._max_bytes:
                    raise ResponseTooLarge(self._too_large_message())
            except ValueError:
                pass

        encodings = _content_encodings(response.headers)
        if len(encodings) > 1:
            raise FetchError(
                "codificación de contenido encadenada no permitida: "
                + ", ".join(encodings)
            )
        encoding = encodings[0] if encodings else "identity"
        if encoding not in SUPPORTED_ENCODINGS:
            raise FetchError(
                f"codificación de contenido no permitida: {encoding}"
            )
        if response.is_stream_consumed:
            # Respuesta ya materializada (transportes falsos de las pruebas):
            # httpx ya la habría descomprimido al leerla.
            body = response.content
            self._check_deadline(deadline)
            if len(body) > self._max_bytes:
                raise ResponseTooLarge(self._too_large_message())
            return body
        if encoding == "identity":
            return self._read_raw(response, deadline)
        return self._read_decompressed(response, deadline, encoding)

    def _check_deadline(self, deadline: float) -> None:
        if time.monotonic() > deadline:
            raise FetchError(self._deadline_message())

    def _read_raw(
        self, response: httpx.Response, deadline: float
    ) -> bytes:
        chunks: list[bytes] = []
        size = 0
        for chunk in response.iter_raw():
            self._check_deadline(deadline)
            size += len(chunk)
            if size > self._max_bytes:
                raise ResponseTooLarge(self._too_large_message())
            chunks.append(chunk)
        return b"".join(chunks)

    def _read_decompressed(
        self,
        response: httpx.Response,
        deadline: float,
        encoding: str,
    ) -> bytes:
        decompressor = None
        prefix = b""
        chunks: list[bytes] = []
        size = 0
        for raw_chunk in response.iter_raw():
            self._check_deadline(deadline)
            if not raw_chunk:
                continue
            if decompressor is None:
                if encoding == "deflate" and len(prefix) + len(raw_chunk) < 2:
                    prefix += raw_chunk
                    continue
                prefix += raw_chunk
                decompressor = _make_decompressor(encoding, prefix)
                raw_chunk = prefix
                prefix = b""
            try:
                size = self._decompress_chunk(
                    decompressor, raw_chunk, chunks, size, deadline
                )
            except zlib.error as exc:
                raise FetchError(
                    f"respuesta comprimida no válida ({encoding}): {exc}"
                ) from None
        if decompressor is None:
            if prefix:
                decompressor = _make_decompressor(encoding, prefix)
            else:
                return b""
        try:
            tail = decompressor.flush()
        except zlib.error as exc:
            raise FetchError(
                f"respuesta comprimida no válida ({encoding}): {exc}"
            ) from None
        if tail:
            size += len(tail)
            if size > self._max_bytes:
                raise ResponseTooLarge(self._too_large_message())
            chunks.append(tail)
        return b"".join(chunks)

    def _decompress_chunk(
        self,
        decompressor,
        data: bytes,
        chunks: list[bytes],
        size: int,
        deadline: float,
    ) -> int:
        pending = data
        while pending:
            self._check_deadline(deadline)
            limit = self._max_bytes - size + 1
            output = decompressor.decompress(pending, limit)
            if output:
                size += len(output)
                if size > self._max_bytes:
                    raise ResponseTooLarge(self._too_large_message())
                chunks.append(output)
            pending = decompressor.unconsumed_tail
        return size

    def _too_large_message(self) -> str:
        mib = self._max_bytes / (1024 * 1024)
        return f"la respuesta pasa de {mib:g} MiB"

    def _deadline_message(self) -> str:
        return f"la descarga pasó del plazo de {self._total_timeout_s:g} s"

    def close(self) -> None:
        """Cierra las conexiones del cliente."""
        self._client.close()

    def __enter__(self) -> "SafeClient":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()


def create_client(
    *,
    resolver: Resolver | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    total_timeout_s: float = DEFAULT_TOTAL_TIMEOUT_S,
    allow_private: bool | None = None,
    transport: httpx.BaseTransport | None = None,
    proxy: str | None = None,
    proxy_auth: tuple[str, str] | None = None,
) -> SafeClient:
    """Crea el cliente protegido que usan los módulos de red saliente."""
    return SafeClient(
        resolver=resolver,
        max_bytes=max_bytes,
        total_timeout_s=total_timeout_s,
        allow_private=allow_private,
        transport=transport,
        proxy=proxy,
        proxy_auth=proxy_auth,
    )
