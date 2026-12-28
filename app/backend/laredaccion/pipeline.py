"""Ciclo de fondo: recoger, etiquetar, agrupar, decidir y purgar.

Cada etapa se ejecuta dentro de su propio `try/except`: un fallo se anota en
el informe del ciclo y el resto de etapas siguen. El hilo de fondo repite el
ciclo cada `tick_s` segundos o en cuanto se pide con `trigger`.
"""

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TypeVar

import httpx

from . import (
    accounts,
    alerts,
    archive,
    clusterer,
    debates,
    digest,
    enricher,
    facts,
    fetcher,
    headlines,
    models,
    movement,
    netguard,
    photo_match,
    proxy,
    redaccion,
    relevance,
    storage,
    userdata,
    videos,
    weekly,
    xbot,
    xstories,
)
from .ai_client import AIClient
from .config import Config, ConfigError, Settings, apply_overrides
from .readcache import ReadCache

_LOGGER = logging.getLogger(__name__)

_MAX_WORKERS = 4
AUTHOR_FETCH_WORKERS = 6
_PURGE_INTERVAL = timedelta(hours=24)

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
    digest: bool
    purged: int
    errors: tuple[str, ...]
    weekly: bool = False
    debates: bool = False
    videos: bool = False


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
        read_cache: ReadCache | None = None,
        proxy_transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._config = config
        self._ai = ai
        self._cache = read_cache or ReadCache(
            max_bytes=config.settings.read_cache_max_mb * 1024 * 1024
        )
        self._preheat: Callable[[], None] | None = None
        self._last_preheat: float | None = None
        self._owns_http = http is None
        self._http = http if http is not None else _protected_client(config)
        self._proxy_transport = proxy_transport
        self._clock = clock
        self._tick_s = tick_s
        self._db_path = db_path
        self._conn = storage.connect(db_path)
        storage.sync_sources(self._conn, config.sources)
        self._last_report: CycleReport | None = None
        self._last_purge: datetime | None = None
        self._last_editorial: dict[str, datetime] = {}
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

    def set_preheat(self, callback: Callable[[], None] | None) -> None:
        """Registra el cálculo de las respuestas anónimas tras un cambio."""
        self._preheat = callback

    def mark_preheat(self) -> None:
        """Anota que el precalentado acaba de lanzarse.

        Lo usa el arranque para que el primer tick no repita otro completo.
        """
        self._last_preheat = time.monotonic()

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
            lambda: self._fetch_page_meta(settings, now, errors),
            0,
        )
        if page_failures:
            errors.append(
                f"páginas: {page_failures} páginas sin leer"
            )
        enrich, cluster, debates_changed, digest_made = self._ai_stages(
            settings, now, errors
        )
        weekly_made = self._stage(
            errors,
            "resumen semanal",
            lambda: self._maybe_weekly(settings, now),
            False,
        )
        self._stage(
            errors,
            "noticia en X",
            lambda: self._maybe_story_tweet(settings, now),
            0,
        )
        self._stage(
            errors,
            "x",
            lambda: self._post_x(settings, now),
            0,
        )
        self._stage(
            errors,
            "foto",
            lambda: archive.take_due_snapshot(self._conn, settings, now),
            False,
        )
        videos_changed = self._stage(
            errors,
            "vídeos",
            lambda: self._run_videos(settings, now, errors),
            False,
        )
        purged = self._purge(settings, now, errors)
        self._stage(
            errors,
            "avisos",
            lambda: alerts.run(self._conn, self._config, settings, now),
            0,
        )

        report = CycleReport(
            started=started,
            finished=self._clock(),
            fetched=fetched,
            failed=failed,
            new_articles=new_articles,
            enrich=enrich,
            cluster=cluster,
            digest=digest_made,
            purged=purged,
            errors=tuple(errors),
            weekly=weekly_made,
            debates=debates_changed,
            videos=videos_changed,
        )
        self._last_report = report
        self._record_cycle(report)
        _LOGGER.info(
            "Ciclo: %d fuentes, %d fallidas, %d artículos nuevos, "
            "%d errores",
            len(fetched),
            len(failed),
            new_articles,
            len(errors),
        )
        if self._changed(report):
            self._cache.bump()
            self._run_preheat()
        return report

    @staticmethod
    def _changed(report: CycleReport) -> bool:
        """¿Cambió algo que vea un visitante anónimo?"""
        # Una recogida correcta puede mover posiciones o niveles de titular
        # sin traer artículos nuevos, y eso cambia el orden de la portada.
        return bool(
            report.fetched
            or report.new_articles
            or report.enrich.tagged
            or report.cluster.new_stories
            or report.cluster.joined
            or report.cluster.retired
            or report.purged
            or report.digest
            or report.weekly
            or report.debates
            or report.videos
        )

    @staticmethod
    def _has_activity(report: CycleReport) -> bool:
        """¿Hizo algo este ciclo? Los ticks vacíos no van al monitor."""
        return bool(
            report.fetched
            or report.failed
            or report.errors
            or report.new_articles
            or report.enrich.tagged
            or report.enrich.failed
            or report.cluster.new_stories
            or report.cluster.joined
            or report.cluster.asked_ai
            or report.digest
            or report.purged
            or report.weekly
            or report.debates
            or report.videos
        )

    def _record_cycle(self, report: CycleReport) -> None:
        """Guarda en el historial solo los ciclos con actividad."""
        if not self._has_activity(report):
            return
        try:
            storage.record_cycle(
                self._conn,
                started=report.started,
                finished=report.finished,
                fetched=len(report.fetched),
                failed=len(report.failed),
                new_articles=report.new_articles,
                tagged=report.enrich.tagged,
                tag_failed=report.enrich.failed,
                new_stories=report.cluster.new_stories,
                joined=report.cluster.joined,
                asked_ai=report.cluster.asked_ai,
                digest=report.digest,
                purged=report.purged,
                errors=report.errors,
            )
        except Exception:
            # El histórico del monitor es informativo: un fallo al guardarlo
            # se registra, pero no invalida las etapas ya ejecutadas ni corta
            # el ciclo de fondo.
            _LOGGER.exception("No se pudo guardar el ciclo en el historial")

    def _run_preheat(self) -> None:
        """Precalienta la caché sin romper el ciclo si falla."""
        callback = self._preheat
        if callback is None:
            return
        try:
            callback()
        except Exception:
            _LOGGER.exception("No se pudo precalentar la caché de lectura")
        finally:
            self._last_preheat = time.monotonic()

    def _preheat_if_due(self) -> None:
        """Repite el precalentado cuando la frescura podría haber envejecido."""
        if self._preheat is None:
            return
        try:
            ttl = float(self.settings().read_cache_ttl_s)
        except Exception:
            _LOGGER.exception(
                "No se pudo leer el TTL de la caché de lectura"
            )
            return
        last = self._last_preheat
        if last is None or time.monotonic() - last >= ttl:
            self._run_preheat()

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
    ) -> tuple[models.EnrichStats, models.ClusterStats, bool, bool]:
        """Etapas que necesitan la IA; sin IA devuelve los valores vacíos."""
        enrich = models.EnrichStats(tagged=0, failed=0)
        cluster = models.ClusterStats(new_stories=0, joined=0, asked_ai=0)
        if self._ai is None or not self._ai.ready:
            self._run_movement(settings, now, errors)
            return enrich, cluster, False, False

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
        self._run_movement(settings, now, errors)
        relevance_saved = self._stage(
            errors,
            "relevancia",
            lambda: relevance.score_pending(
                self._conn, self._ai, settings, now
            ),
            0,
        )
        facts_saved = self._stage(
            errors,
            "hechos",
            lambda: facts.check_pending(self._conn, self._ai, settings, now),
            0,
        )
        if relevance_saved or facts_saved:
            self._cache.bump()
        self._stage(
            errors,
            "titulares",
            lambda: headlines.generate_titles(
                self._conn, self._ai, settings, now
            ),
            0,
        )
        debates_changed = self._stage(
            errors,
            "debates",
            lambda: debates.refresh(self._conn, self._ai, settings, now),
            False,
        )
        self._stage(
            errors,
            "redaccion",
            lambda: self._run_redaccion(settings, now, errors),
            0,
        )
        digest_made = self._stage(
            errors,
            "resumen",
            lambda: self._maybe_digest(settings, now),
            False,
        )
        return enrich, cluster, debates_changed, digest_made

    def _run_movement(
        self, settings: Settings, now: datetime, errors: list[str]
    ) -> int:
        """Anota las portadas de las historias, con o sin IA."""
        return self._stage(
            errors,
            "movimiento",
            lambda: movement.record(self._conn, settings, now),
            0,
        )

    def _run_videos(self, settings: Settings, now: datetime, errors: list[str]) -> bool:
        """Actualiza la sección Vídeo; sin competiciones no hace ninguna petición."""
        if not self._config.videos:
            return False
        _proxy_config, proxy_client = self._proxy_client(settings, errors)
        client = proxy_client if proxy_client is not None else self._http
        site_url = self._config.public_url
        if not site_url.endswith("/"):
            site_url += "/"
        try:
            stats = videos.refresh(
                self._conn,
                self._config.videos,
                client,
                now,
                site_url,
            )
        finally:
            if proxy_client is not None:
                proxy_client.close()
        for error in stats.errors:
            errors.append(f"vídeos: {error}")
        return stats.changed

    def _run_redaccion(
        self, settings: Settings, now: datetime, errors: list[str]
    ) -> int:
        """Genera redacciones propias para el top de portada con presupuesto."""
        if (
            not settings.redaccion.activada
            or self._ai is None
            or not getattr(self._ai, "ready", True)
        ):
            return 0
        proxy_config, proxy_client = self._proxy_client(settings, errors)
        modes = {
            source.id: source.proxy_mode
            for source in storage.list_sources(self._conn)
        }

        def fetch_html(article: models.Article):
            mode = modes.get(article.source_id, "direct")
            state = proxy.source_state(self._conn, article.source_id)
            plan = proxy.plan_for(mode, state, now, proxy_client)
            if proxy_client is None and plan.mode != "always":
                plan = None
            page = fetcher.fetch_article_html(self._http, article.url, plan)
            return page.html, page.error

        try:
            stats = redaccion.process_pending(
                self._conn,
                self._ai,
                settings,
                now,
                fetch_html=fetch_html,
            )
        finally:
            if proxy_client is not None:
                proxy_client.close()
        embedded = photo_match.embed_headlines(self._conn, self._ai)
        if stats.generated or embedded:
            # Las entradas con el texto anterior se siguen sirviendo al
            # instante y se recalculan en segundo plano; invalidate_all dejaba
            # la caché vacía y la primera visita pagaba 20+ s en frío.
            self._cache.bump()
        if stats.generated or stats.failed or stats.extracted:
            _LOGGER.info(
                "Redacción propia: %d generadas, %d fallidas, %d textos extraídos",
                stats.generated,
                stats.failed,
                stats.extracted,
            )
        return stats.generated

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
                cycles_before=now - timedelta(
                    days=settings.monitor.cycles_keep_days
                ),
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
            self._preheat_if_due()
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

        proxy_config, proxy_client = self._proxy_client(settings, errors)
        try:
            outcomes = self._fetch_all(
                due, settings, now, errors, proxy_client
            )
        finally:
            if proxy_client is not None:
                proxy_client.close()
        owners = {
            fetcher.site_host(source.home_url): source.id for source in sources
        }
        outcomes = {
            source_id: fetcher.without_foreign_items(outcome, source_id, owners)
            for source_id, outcome in outcomes.items()
        }
        return self._save_fetches(
            due, outcomes, now, errors, settings, proxy_config
        )

    def _proxy_client(self, settings: Settings, errors: list[str]):
        """Proxy guardado y cliente ya enganchado, si está activo."""
        try:
            proxy_config = proxy.get_config(self._conn)
        except Exception as exc:
            errors.append(f"proxy: {exc}")
            return None, None
        if proxy_config is None or not proxy_config.enabled:
            return proxy_config, None
        try:
            client = proxy.build_client(
                proxy_config,
                settings.proxy,
                self._config.settings.fetch.max_bytes,
                self._proxy_transport,
            )
        except Exception as exc:
            errors.append(f"proxy: {exc}")
            return proxy_config, None
        return proxy_config, client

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
        now: datetime,
        errors: list[str],
        proxy_client: object | None,
    ) -> dict[str, models.FetchOutcome]:
        """Descarga las fuentes en paralelo; el resultado se guarda después."""
        outcomes: dict[str, models.FetchOutcome] = {}
        editorial_pages = {
            page.source_id: page
            for page in self._config.editorial_pages.pages
        }
        interval = timedelta(
            minutes=self._config.editorial_pages.interval_min
        )
        max_age_days = self._config.editorial_pages.max_age_days
        try:
            with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
                started: dict[str, float] = {}
                futures = {}
                for source in sources:
                    state = proxy.source_state(self._conn, source.id)
                    plan = proxy.plan_for(
                        source.proxy_mode, state, now, proxy_client
                    )
                    started[source.id] = time.monotonic()
                    page = editorial_pages.get(source.id)
                    if page is not None:
                        previous = self._last_editorial.get(source.id)
                        if previous is not None and now - previous < interval:
                            page = None
                        else:
                            self._last_editorial[source.id] = now
                    if page is None:
                        futures[source.id] = pool.submit(
                            fetcher.fetch_source,
                            source,
                            self._http,
                            settings.min_title_len,
                            plan,
                        )
                    else:
                        futures[source.id] = pool.submit(
                            fetcher.fetch_source,
                            source,
                            self._http,
                            settings.min_title_len,
                            plan,
                            editorial_page=page,
                            now=now,
                            max_age_days=max_age_days,
                        )
                for source in sources:
                    try:
                        outcome = futures[source.id].result()
                    except Exception as exc:
                        errors.append(f"recogida {source.id}: {exc}")
                        continue
                    latency = int(
                        (time.monotonic() - started[source.id]) * 1000
                    )
                    outcomes[source.id] = replace(
                        outcome, latency_ms=latency
                    )
        except Exception as exc:
            errors.append(f"recogida: {exc}")
        return outcomes

    def _save_fetches(
        self,
        sources: list[models.SourceRow],
        outcomes: dict[str, models.FetchOutcome],
        now: datetime,
        errors: list[str],
        settings: Settings,
        proxy_config: proxy.ProxyConfig | None,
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
            self._remember_proxy(source, outcome, settings, proxy_config, now)
            if outcome.ok:
                fetched.append(source.id)
                new_articles += len(new_ids)
            else:
                failed.append(source.id)
        return tuple(fetched), tuple(failed), new_articles

    def _remember_proxy(
        self,
        source: models.SourceRow,
        outcome: models.FetchOutcome,
        settings: Settings,
        proxy_config: proxy.ProxyConfig | None,
        now: datetime,
    ) -> None:
        """Salud del proxy y memoria del modo automático tras una recogida."""
        active = proxy_config is not None and proxy_config.enabled
        if active and outcome.via_proxy:
            # Un código del medio (403, 404, 500...) no es un fallo del proxy:
            # solo cuentan los errores de transporte, autenticación o resolución.
            if outcome.ok or proxy.is_proxy_failure(outcome.error):
                try:
                    proxy.record_health(
                        self._conn,
                        ok=outcome.ok,
                        now=now,
                        latency_ms=outcome.latency_ms,
                        error=None if outcome.ok else outcome.error,
                    )
                except Exception:
                    _LOGGER.exception("No se pudo guardar la salud del proxy")
        if source.proxy_mode != "auto":
            return
        try:
            if outcome.direct_ok:
                proxy.reset_direct_failures(self._conn, source.id)
            elif active and outcome.direct_blocked:
                proxy.register_direct_failure(
                    self._conn, source.id, settings.proxy, now
                )
        except Exception:
            _LOGGER.exception(
                "No se pudo guardar la memoria del proxy de %s", source.id
            )

    def _fetch_page_meta(
        self, settings: Settings, now: datetime, errors: list[str]
    ) -> int:
        """Busca firmas e imágenes que faltan; guarda desde el hilo del ciclo.

        Devuelve cuántas páginas no se pudieron leer. Los fallos al preparar el
        proxy se anotan en los `errors` del ciclo.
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

        proxy_config, proxy_client = self._proxy_client(settings, errors)
        modes = {
            source.id: source.proxy_mode
            for source in storage.list_sources(self._conn)
        }
        plans: dict[int, proxy.ProxyPlan | None] = {}
        for article in articles:
            mode = modes.get(article.source_id, "direct")
            state = proxy.source_state(self._conn, article.source_id)
            plan = proxy.plan_for(mode, state, now, proxy_client)
            if proxy_client is None and plan.mode != "always":
                plan = None
            plans[article.id] = plan

        failures = 0
        try:
            with ThreadPoolExecutor(
                max_workers=AUTHOR_FETCH_WORKERS
            ) as pool:
                started: dict[int, float] = {}
                futures = {}
                for article in articles:
                    started[article.id] = time.monotonic()
                    plan = plans[article.id]
                    if plan is None:
                        futures[article.id] = pool.submit(
                            fetcher.fetch_page_meta, self._http, article.url
                        )
                    else:
                        futures[article.id] = pool.submit(
                            fetcher.fetch_page_meta,
                            self._http,
                            article.url,
                            plan,
                        )
                for article in articles:
                    try:
                        meta = futures[article.id].result()
                    except Exception as exc:
                        failures += 1
                        _LOGGER.warning(
                            "Página del artículo %s falló: %s",
                            article.id,
                            exc,
                        )
                        continue
                    if (
                        meta.via_proxy
                        and proxy_config is not None
                        and proxy_config.enabled
                        and (
                            meta.proxy_error is None
                            or proxy.is_proxy_failure(meta.proxy_error)
                        )
                    ):
                        latency = int(
                            (time.monotonic() - started[article.id])
                            * 1000
                        )
                        try:
                            proxy.record_health(
                                self._conn,
                                ok=meta.proxy_error is None,
                                now=now,
                                latency_ms=latency,
                                error=meta.proxy_error,
                            )
                        except Exception:
                            _LOGGER.exception(
                                "No se pudo guardar la salud del proxy"
                            )
                    try:
                        image = None if meta.image in generic else meta.image
                        storage.set_page_meta(
                            self._conn,
                            article.id,
                            meta.author,
                            image,
                            meta.image_credit if image is not None else None,
                        )
                    except Exception:
                        _LOGGER.exception(
                            "No se pudieron guardar firma e imagen del "
                            "artículo %s",
                            article.id,
                        )
        finally:
            if proxy_client is not None:
                proxy_client.close()
        return failures

    def _maybe_weekly(self, settings: Settings, now: datetime) -> bool:
        """Genera el resumen semanal que falte (domingo a la hora fijada)."""
        latest = storage.latest_weekly_digest(self._conn)
        latest_day = latest["day"] if latest is not None else None
        due = weekly.weekly_due(now, latest_day, settings)
        if due is None:
            return False
        items = weekly.build_weekly(self._conn, due, settings)
        if not items:
            # Sin noticias en varios medios (base nueva): nada que guardar.
            return False
        storage.save_weekly_digest(self._conn, due.date(), now, items)
        if settings.x_post_weekly and self._x_ready():
            try:
                xbot.enqueue_weekly_report(
                    self._conn, items, self._config.public_url, now
                )
            except Exception:
                _LOGGER.exception("No se pudo encolar el informe semanal en X")
        return True

    def _x_ready(self) -> bool:
        """¿Hay credenciales o cookies para publicar en X?"""
        if self._config.x_mode == "twikit":
            return xbot.twikit_ready(
                self._config.x_username,
                self._config.x_password,
                self._config.data_dir / "x_cookies.json",
            )
        return xbot.is_active(xbot.get_config(self._conn))

    def _post_x(self, settings: Settings, now: datetime) -> int:
        """Publica la cola del bot de X según el modo configurado."""
        if self._config.x_mode == "twikit":
            username = self._config.x_username
            password = self._config.x_password
            cookies_path = self._config.data_dir / "x_cookies.json"
            if not xbot.twikit_ready(username, password, cookies_path):
                return 0
            config_now = xbot.get_config(self._conn)
            limit = (
                config_now.daily_limit
                if config_now is not None
                else settings.x_daily_limit
            )
            return xbot.post_due_twikit(
                self._conn,
                now,
                username=username,
                password=password,
                email=self._config.x_email,
                totp_secret=self._config.x_totp_secret,
                proxy=self._config.x_proxy or None,
                cookies_path=cookies_path,
                daily_limit=limit,
            )
        config_now = xbot.get_config(self._conn)
        if not xbot.is_active(config_now):
            return 0
        client = xbot.create_client()
        try:
            return xbot.post_due(self._conn, client, now)
        finally:
            client.close()

    def _x_fonts_dir(self) -> Path | None:
        """Carpeta de fuentes de las tarjetas, solo con twikit y frontend."""
        if (
            self._config.x_mode == "twikit"
            and self._config.frontend_dir is not None
        ):
            return self._config.frontend_dir / "fonts"
        return None

    def _maybe_story_tweet(
        self, settings: Settings, now: datetime
    ) -> int | None:
        """Encola en X la siguiente noticia recién entrada en Portada."""
        if not settings.x_post_stories or not self._x_ready():
            return None
        return xstories.enqueue_next(
            self._conn, settings, self._config.public_url, now
        )

    def _maybe_digest(self, settings: Settings, now: datetime) -> bool:
        """Genera el resumen diario global con los ajustes del administrador."""
        admin = accounts.first_admin(self._conn)
        effective = settings
        if admin is not None:
            effective = apply_overrides(
                settings,
                userdata.get_user_overrides(self._conn, admin.id),
            )
        latest = userdata.latest_digest(self._conn)
        if not digest.digest_due(now, effective.digest_hour, latest):
            return False
        item = digest.generate_digest(self._conn, self._ai, effective, now)
        if settings.x_post_digest and self._x_ready():
            try:
                xbot.enqueue_daily_report(
                    self._conn,
                    item,
                    self._config.public_url,
                    now,
                    fonts_dir=self._x_fonts_dir(),
                )
            except Exception:
                _LOGGER.exception("No se pudo encolar el informe diario en X")
        return True
