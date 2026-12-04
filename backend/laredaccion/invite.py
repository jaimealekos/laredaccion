"""Consola: genera una invitación nueva para una cuenta.

Uso: `python -m laredaccion.invite <usuario>` desde `backend/`. Imprime el
enlace para poder pasarlo a mano cuando el correo no está configurado.
"""

import argparse
import os
import sys
from pathlib import Path

from . import accounts, storage
from .config import load_config
from .mailer import effective_smtp, invite_link, send_invitation


def main(argv: list[str] | None = None) -> int:
    """Genera la invitación, intenta mandarla e imprime el enlace."""
    parser = argparse.ArgumentParser(
        description="Genera una invitación para una cuenta de La Redacción"
    )
    parser.add_argument("username", help="nombre de usuario de la cuenta")
    args = parser.parse_args(argv)

    backend_dir = Path(__file__).resolve().parent.parent
    config_dir = Path(
        os.environ.get("LAREDACCION_CONFIG_DIR", backend_dir.parent / "config")
    )
    env = dict(os.environ)
    if not env.get("LAREDACCION_AI_KEY"):
        env["LAREDACCION_AI_DISABLED"] = "1"
    config = load_config(config_dir, env)
    db_path = config.data_dir / "laredaccion.db"

    conn = storage.connect(db_path)
    try:
        user = accounts.find_user_by_username(conn, args.username)
        if user is None:
            print(
                f"No existe ninguna cuenta con el usuario '{args.username}'",
                file=sys.stderr,
            )
            return 1
        token = accounts.create_invite(conn, user.id)
        link = invite_link(config.public_url, token)
        smtp, _ = effective_smtp(conn, config.smtp)
        reason = send_invitation(smtp, user.email, user.username, link)
        print(link)
        if reason is not None:
            print(
                f"No se pudo enviar el correo ({reason}). "
                "Pasa este enlace a mano.",
                file=sys.stderr,
            )
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
