"""Cifrado de secretos en reposo con AES-256-GCM.

La clave sale de `LAREDACCION_SECRET_KEY` (64 hex) o, si no está, se genera una
vez en `<data>/secret.key` con permisos 0600. El formato guardado es
`v1:<nonce en base64>:<cifrado en base64>` y cada registro usa su id como dato
asociado: mover el secreto a otra fila deja de descifrarlo.
"""

import base64
import os
import secrets
from collections.abc import Mapping
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ENV_KEY = "LAREDACCION_SECRET_KEY"
KEY_FILE = "secret.key"
_PREFIX = "v1"
_KEY_BYTES = 32
_NONCE_BYTES = 12
_HEX_LENGTH = _KEY_BYTES * 2


class SecretBoxError(Exception):
    """Secreto ilegible o clave ausente; el mensaje explica qué revisar."""


def load_key(
    data_dir: Path | str,
    env: Mapping[str, str] | None = None,
) -> bytes:
    """Devuelve la clave de 32 bytes del entorno o la crea en `data_dir`."""
    values = os.environ if env is None else env
    raw = (values.get(ENV_KEY) or "").strip()
    if raw:
        return _parse_key(raw)

    directory = Path(data_dir)
    path = directory / KEY_FILE
    if path.is_file():
        return _read_key_file(path)

    directory.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(_KEY_BYTES)
    try:
        descriptor = os.open(
            path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
        )
    except FileExistsError:
        # Otra instancia la creó entre la comprobación y el intento: se usa.
        return _read_key_file(path)
    try:
        with os.fdopen(descriptor, "w", encoding="ascii") as handle:
            handle.write(key.hex())
    except OSError as exc:
        raise SecretBoxError(
            f"No se pudo escribir la clave de secretos en {path}: {exc}"
        ) from exc
    if os.name == "posix":
        # Si no se pueden fijar los permisos, el error no se oculta.
        os.chmod(path, 0o600)
    return key


def _read_key_file(path: Path) -> bytes:
    """Lee y valida una clave ya guardada en `path`."""
    try:
        return _parse_key(path.read_text(encoding="ascii").strip())
    except OSError as exc:
        raise SecretBoxError(
            f"No se pudo leer la clave de secretos en {path}: {exc}"
        ) from exc


def _parse_key(raw: str) -> bytes:
    if len(raw) != _HEX_LENGTH:
        raise SecretBoxError(
            f"{ENV_KEY} debe ser 64 caracteres hexadecimales (32 bytes)"
        )
    try:
        key = bytes.fromhex(raw)
    except ValueError as exc:
        raise SecretBoxError(
            f"{ENV_KEY} debe ser 64 caracteres hexadecimales (32 bytes)"
        ) from exc
    if len(key) != _KEY_BYTES:
        raise SecretBoxError(
            f"{ENV_KEY} debe ser 64 caracteres hexadecimales (32 bytes)"
        )
    return key


class SecretBox:
    """Cifra y descifra secretos atados al id del registro."""

    def __init__(self, key: bytes) -> None:
        if len(key) != _KEY_BYTES:
            raise SecretBoxError("La clave de secretos debe tener 32 bytes")
        self._aes = AESGCM(key)

    @classmethod
    def for_data_dir(
        cls,
        data_dir: Path | str,
        env: Mapping[str, str] | None = None,
    ) -> "SecretBox":
        return cls(load_key(data_dir, env))

    def encrypt(self, plaintext: str, record_id: str) -> str:
        """Cifra un texto y devuelve el token `v1:<nonce>:<cifrado>`."""
        nonce = os.urandom(_NONCE_BYTES)
        ciphertext = self._aes.encrypt(
            nonce, plaintext.encode("utf-8"), str(record_id).encode("utf-8")
        )
        return f"{_PREFIX}:{_b64(nonce)}:{_b64(ciphertext)}"

    def decrypt(self, token: str, record_id: str) -> str:
        """Descifra un token; lanza `SecretBoxError` si no cuadra."""
        parts = token.split(":")
        if len(parts) != 3 or parts[0] != _PREFIX:
            raise SecretBoxError("El secreto guardado tiene un formato desconocido")
        try:
            nonce = _unb64(parts[1])
            ciphertext = _unb64(parts[2])
        except (ValueError, TypeError) as exc:
            raise SecretBoxError("El secreto guardado no es base64 válido") from exc
        try:
            plaintext = self._aes.decrypt(
                nonce, ciphertext, str(record_id).encode("utf-8")
            )
        except InvalidTag as exc:
            raise SecretBoxError(
                "No se pudo descifrar el secreto: la clave no es la correcta"
            ) from exc
        return plaintext.decode("utf-8")


def is_encrypted(value: str) -> bool:
    """Indica si un valor ya está en el formato cifrado."""
    return value.startswith(f"{_PREFIX}:")


def _b64(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.b64decode(value.encode("ascii"), validate=True)
