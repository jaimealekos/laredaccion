"""Ciclo de fondo: recoger, etiquetar, agrupar, decidir y purgar.

Cada etapa se ejecuta dentro de su propio `try/except`: un fallo se anota en
el informe del ciclo y el resto de etapas siguen. El hilo de fondo repite el
ciclo cada `tick_s` segundos o en cuanto se pide con `trigger`.
"""

import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TypeVar

import httpx

from . import (
    accounts,
    archive,
    clusterer,
    digest,
    enricher,
    fetcher,
    interest,
    models,
    netguard,
    storage,
    userdata,
    views,
)
from .ai_client import AIClient, AIError
from .config import Config, ConfigError, Settings, apply_overrides

_LOGGER = logging.getLogger(__name__)

_MAX_WORKERS = 4
AUTHOR_FETCH_WORKERS = 6
_PURGE_INTERVAL = timedelta(hours=24)
_VIEW_WINDOW = timedelta(days=2)

_T = TypeVar("_T")


@dataclass(frozen=True)
class CycleReport:
    """Resultado de un ciclo completo del pipeline."""

    started: datetime
    finished: datetime
    fetched: tuple[str, ...]
    failed: tuple[str, ...]
    new_articles: int
    enrich: models.EnrichStats
    cluster: models.ClusterStats
    view_matches: int
    digest: bool
    purged: int
    errors: tuple[str, ...]


def _protected_client(config: Config) -> netguard.SafeClient:
    """Cliente de red saliente para todo lo que viene de terceros."""
    fetch = config.settings.fetch
    return netguard.create_client(
        max_bytes=fetch.max_bytes,
        total_timeout_s=fetch.total_timeout_s,
    )


class Pipeline:
    """Ciclo de fondo con su propia conexión a SQLite."""

    def __init__(
        self,
        config: Config,
        db_path: Path,
        ai: AIClient | None,
        http: httpx.Client | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        tick_s: float = 60.0,
    ) -> None:
        self._config = config
        self._ai = ai
        self._owns_http = http is None
        self._http = http if http is not None else _protected_client(config)
        self._clock = clock
        self._tick_s = tick_s
        self._db_path = db_path
        self._conn = storage.connect(db_path)
        storage.sync_sources(self._conn, config.sources)
        self._last_report: CycleReport | None = None
        self._last_purge: datetime | None = None
        self._settings_error: str | None = None
        self._settings_lock = threading.Lock()
        self._wake = threading.Event()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._closed = False

    @property
    def last_report(self) -> CycleReport | None:
        """Informe del último ciclo terminado, o `None` si aún no hubo."""
        return self._last_report

    def settings(self) -> Settings:
        """Ajustes vigentes, con lo que la web haya guardado encima.

        Abre una conexión corta para poder llamarse desde los hilos de la API
        sin compartir la conexión del ciclo.
        """
        try:
            conn = storage.connect(self._db_path)
            try:
                overrides = userdata.get_overrides(conn)
            finally:
                conn.close()
            return apply_overrides(self._config.settings, overrides)
        except ConfigError as exc:
            with self._settings_lock:
                self._settings_error = str(exc)
            return self._config.settings

    def run_cycle(self, force: bool = False) -> CycleReport:
        """Ejecuta todas las etapas y devuelve el informe del ciclo."""
        started = self._clock()
        now = started
        errors: list[str] = []

        settings = self._cycle_settings(errors)
        fetched, failed, new_articles = self._fetch_due(
            settings, now, force, errors
        )
        page_failures = self._stage(
            errors,
            "páginas",
            lambda: self._fetch_page_meta(settings),
            0,
        )
        if page_failures:
            errors.append(
                f"páginas: {page_failures} páginas sin leer"
            )
        enrich, cluster, view_matches, digest_made = self._ai_stages(
            settings, now, errors
        )
        self._stage(
            errors,
            "foto",
            lambda: archive.take_due_snapshot(self._conn, settings, now),
            False,
        )
        purged = self._purge(settings, now, errors)

        report = CycleReport(
            started=started,
            finished=self._clock(),
            fetched=fetched,
            failed=failed,
            new_articles=new_articles,
            enrich=enrich,
            cluster=cluster,
            view_matches=view_matches,
            digest=digest_made,
            purged=purged,
            errors=tuple(errors),
        )
        self._last_report = report
        _LOGGER.info(
            "Ciclo: %d fuentes, %d fallidas, %d artículos nuevos, "
            "%d errores",
            len(fetched),
            len(failed),
            new_articles,
            len(errors),
        )
        return report

    def _cycle_settings(self, errors: list[str]) -> Settings:
        """Ajustes del ciclo, anotando el error pendiente de la web."""
        try:
            settings = self.settings()
        except Exception as exc:
            errors.append(f"ajustes: {exc}")
            settings = self._config.settings
        pending = self._take_settings_error()
        if pending is not None:
            errors.append(f"ajustes: {pending}")
        return settings

    def _ai_stages(
        self, settings: Settings, now: datetime, errors: list[str]
    ) -> tuple[models.EnrichStats, models.ClusterStats, int, bool]:
        """Etapas que necesitan la IA; sin IA devuelve los valores vacíos."""
        enrich = models.EnrichStats(tagged=0, failed=0)
        cluster = models.ClusterStats(new_stories=0, joined=0, asked_ai=0)
        if self._ai is None or not self._ai.ready:
            return enrich, cluster, 0, False

        enrich = self._stage(
            errors,
            "etiquetado",
            lambda: enricher.enrich_pending(
                self._conn,
                self._ai,
                self._config.ai.batch_size,
                self._config.ai.max_attempts,
            ),
            enrich,
        )
        cluster = self._stage(
            errors,
            "agrupado",
            lambda: clusterer.cluster_pending(
                self._conn, self._ai, settings.cluster, now
            ),
            cluster,
        )
        view_matches = self._stage(
            errors,
            "vistas",
            lambda: views.match_new(
                self._conn,
                self._ai,
                settings.views,
                now - _VIEW_WINDOW,
            ),
            0,
        )
        self._stage(
            errors,
            "perfil",
            lambda: self._update_profiles(settings, now),
            0,
        )
        digest_made = self._stage(
            errors,
            "resumen",
            lambda: self._maybe_digest(settings, now),
            False,
        )
        return enrich, cluster, view_matches, digest_made

    def _update_profiles(self, settings: Settings, now: datetime) -> int:
        """Recalcula el perfil de cada cuenta con eventos en la ventana."""
        since = now - timedelta(days=settings.interest.window_days)
        updated = 0
        failed: list[str] = []
        for user in accounts.list_users(self._conn):
            if not userdata.events_since(self._conn, user.id, since):
                continue
            overrides = userdata.get_user_overrides(self._conn, user.id)
            try:
                interest.update_profile(
                    self._conn,
                    self._ai,
                    overrides.get("profile_text", ""),
                    settings.interest,
                    now,
                    user_id=user.id,
                )
            except AIError as exc:
                # Un fallo con una cuenta no deja sin perfil a las demás.
                failed.append(f"{user.username}: {exc}")
                continue
            updated += 1
        if failed:
            raise AIError("Perfil sin actualizar para " + "; ".join(failed))
        return updated

    def _purge(
        self, settings: Settings, now: datetime, errors: list[str]
    ) -> int:
        """Purga lo caducado si toca; devuelve cuántos vectores vació."""
        if self._last_purge is not None and now - self._last_purge <= _PURGE_INTERVAL:
            return 0
        result = self._stage(
            errors,
            "purga",
            lambda: storage.purge(
                self._conn,
                now - timedelta(days=settings.retention_days),
            ),
            None,
        )
        if result is None:
            return 0
        self._last_purge = now
        return result

    def start(self) -> None:
        """Lanza el hilo de fondo si no estaba ya en marcha."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._wake.clear()
        self._thread = threading.Thread(
            target=self._loop, name="pipeline", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        """Pide parar el hilo, lo espera y cierra la conexión."""
        self._stop_event.set()
        self._wake.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
            if thread.is_alive():
                _LOGGER.warning(
                    "El ciclo de fondo no terminó en %.1f s; "
                    "no se cierra su conexión",
                    timeout,
                )
                return
        if not self._closed:
            self._closed = True
            self._conn.close()
        if self._owns_http:
            self._owns_http = False
            self._http.close()

    def trigger(self) -> None:
        """Pide un ciclo inmediato y forzado."""
        self._wake.set()

    def _loop(self) -> None:
        force = False
        while not self._stop_event.is_set():
            self._wake.clear()
            try:
                self.run_cycle(force=force)
            except Exception:
                _LOGGER.exception(
                    "Ciclo del pipeline falló de forma inesperada"
                )
            triggered = self._wake.wait(self._tick_s)
            if self._stop_event.is_set():
                break
            force = triggered

    def _take_settings_error(self) -> str | None:
        with self._settings_lock:
            error = self._settings_error
            self._settings_error = None
        return error

    def _stage(
        self,
        errors: list[str],
        name: str,
        action: Callable[[], _T],
        default: _T,
    ) -> _T:
        """Ejecuta una etapa; si falla, anota el error y devuelve el valor por defecto."""
        try:
            return action()
        except Exception as exc:
            errors.append(f"{name}: {exc}")
            return default

    def _fetch_due(
        self,
        settings: Settings,
        now: datetime,
        force: bool,
        errors: list[str],
    ) -> tuple[tuple[str, ...], tuple[str, ...], int]:
        """Recoge las fuentes vencidas; devuelve recogidas, fallidas y nuevos."""
        try:
            sources = [
                source
                for source in storage.list_sources(self._conn)
                if source.enabled
            ]
            last = storage.last_attempts(self._conn)
        except Exception as exc:
            errors.append(f"recogida: {exc}")
            return (), (), 0

        due = [
            source
            for source in sources
            if force or self._is_due(source, settings, last, now)
        ]
        if not due:
            return (), (), 0

        outcomes = self._fetch_all(due, settings, errors)
        return self._save_fetches(due, outcomes, now, errors)

    def _is_due(
        self,
        source: models.SourceRow,
        settings: Settings,
        last: dict[str, datetime],
        now: datetime,
    ) -> bool:
        cadence = source.cadence_min or settings.cadence_min
        previous = last.get(source.id)
        if previous is None:
            return True
        return previous < now - timedelta(minutes=cadence)

    def _fetch_all(
        self,
        sources: list[models.SourceRow],
        settings: Settings,
        errors: list[str],
    ) -> dict[str, models.FetchOutcome]:
        """Descarga las fuentes en paralelo; el resultado se guarda después."""
        outcomes: dict[str, models.FetchOutcome] = {}
        try:
            with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
                futures = {
                    source.id: pool.submit(
                        fetcher.fetch_source,
                        source,
                        self._http,
                        settings.min_title_len,
                    )
                    for source in sources
                }
                for source in sources:
                    try:
                        outcomes[source.id] = futures[source.id].result()
                    except Exception as exc:
                        errors.append(f"recogida {source.id}: {exc}")
        except Exception as exc:
            errors.append(f"recogida: {exc}")
        return outcomes

    def _save_fetches(
        self,
        sources: list[models.SourceRow],
        outcomes: dict[str, models.FetchOutcome],
        now: datetime,
        errors: list[str],
    ) -> tuple[tuple[str, ...], tuple[str, ...], int]:
        """Guarda las recogidas desde el hilo del ciclo, no desde el pool."""
        fetched: list[str] = []
        failed: list[str] = []
        new_articles = 0
        for source in sources:
            outcome = outcomes.get(source.id)
            if outcome is None:
                continue
            try:
                new_ids = storage.record_fetch(
                    self._conn, source.id, outcome, now
                )
            except Exception as exc:
                errors.append(f"recogida {source.id}: {exc}")
                continue
            if outcome.ok:
                fetched.append(source.id)
                new_articles += len(new_ids)
            else:
                failed.append(source.id)
        return tuple(fetched), tuple(failed), new_articles

    def _fetch_page_meta(self, settings: Settings) -> int:
        """Busca firmas e imágenes que faltan; guarda desde el hilo del ciclo.

        Devuelve cuántas páginas no se pudieron leer.
        """
        limit = settings.author_fetch_max
        if limit <= 0:
            return 0
        articles = storage.articles_missing_page_meta(self._conn, limit)
        if not articles:
            return 0
        generic = storage.generic_images(
            self._conn,
            settings.generic_image_min_articles,
            storage.GENERIC_IMAGE_WINDOW_DAYS,
        )

        failures = 0
        with ThreadPoolExecutor(max_workers=AUTHOR_FETCH_WORKERS) as pool:
            futures = {
                article.id: pool.submit(
                    fetcher.fetch_page_meta, self._http, article.url
                )
                for article in articles
            }
            for article in articles:
                try:
                    meta = futures[article.id].result()
                except Exception as exc:
                    failures += 1
                    _LOGGER.warning(
                        "Página del artículo %s falló: %s", article.id, exc
                    )
                    continue
                try:
                    image = None if meta.image in generic else meta.image
                    storage.set_page_meta(
                        self._conn, article.id, meta.author, image
                    )
                except Exception:
                    _LOGGER.exception(
                        "No se pudieron guardar firma e imagen del artículo %s",
                        article.id,
                    )
        return failures

    def _maybe_digest(self, settings: Settings, now: datetime) -> bool:
        """Genera el resumen diario global con los ajustes del administrador."""
        admin = accounts.first_admin(self._conn)
        user_id = admin.id if admin is not None else None
        effective = settings
        if admin is not None:
            effective = apply_overrides(
                settings,
                userdata.get_user_overrides(self._conn, admin.id),
            )
        latest = userdata.latest_digest(self._conn)
        if not digest.digest_due(now, effective.digest_hour, latest):
            return False
        digest.generate_digest(
            self._conn, self._ai, effective, now, user_id
        )
        return True
