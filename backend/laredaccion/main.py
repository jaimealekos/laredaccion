"""Arranque del proceso: configuración, base de datos, ciclo y servidor.

Se ejecuta con `python -m laredaccion.main` desde `backend/`.
"""

import logging
import os
import threading
from pathlib import Path

import httpx
import uvicorn

from . import accounts, storage, userdata
from .ai_client import AIClient, AIConfigStore
from .api import create_app
from .config import load_config
from .pipeline import Pipeline

_LOGGER = logging.getLogger(__name__)


def main() -> None:
    """Arranca la API y el ciclo de fondo hasta que se interrumpa."""
    # Ficheros y base de datos solo para el usuario del proceso.
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO)

    backend_dir = Path(__file__).resolve().parent.parent
    config_dir = Path(
        os.environ.get("LAREDACCION_CONFIG_DIR", backend_dir.parent / "config")
    )
    config = load_config(config_dir, os.environ)
    db_path = config.data_dir / "laredaccion.db"

    # Cliente de los proveedores de IA (hosts fijos); lo de terceros va por netguard.
    http = httpx.Client()
    usage_lock = threading.Lock()
    usage_conn = storage.connect(db_path)
    accounts.ensure_initial_admin(
        usage_conn,
        config.admin_username,
        config.admin_email,
        config.smtp,
        config.public_url,
    )

    def usage_sink(record) -> None:
        try:
            with usage_lock:
                userdata.record_ai_usage(usage_conn, record)
        except Exception:
            _LOGGER.exception(
                "No se pudo registrar el consumo de IA; la llamada sigue"
            )

    ai_store = AIConfigStore(db_path, config.ai, config.provider_env_keys)
    ai = None
    pipeline = None
    try:
        if not config.ai_disabled:
            ai = AIClient(config.ai, ai_store, usage_sink)

        pipeline = Pipeline(config, db_path, ai)
        pipeline.start()
        app = create_app(
            config, db_path, pipeline, ai, http, ai_store=ai_store
        )
        trusted_proxies = (
            os.environ.get("LAREDACCION_TRUSTED_PROXIES") or "127.0.0.1"
        )
        uvicorn.run(
            app,
            host="0.0.0.0",
            port=config.port,
            workers=1,
            proxy_headers=True,
            forwarded_allow_ips=trusted_proxies,
        )
    finally:
        if pipeline is not None:
            pipeline.stop()
        if ai is not None:
            ai.close()
        usage_conn.close()
        http.close()


if __name__ == "__main__":
    main()
