"""Caché en memoria de las respuestas de lectura y de las imágenes genéricas.

Comparte un contador de versión de datos entre la API y el pipeline del mismo
proceso. Cada entrada guarda la versión con la que se calculó, así que un
`bump()` la marca como vieja: se sigue sirviendo al momento y se encarga su
recálculo a un hilo de trabajo. Las escrituras que no pueden esperar borran la
entrada afectada y la siguiente petición la calcula al momento.
"""

import logging
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import Any, TypeVar

DEFAULT_MAX_BYTES = 64 * 1024 * 1024
# Tras un recálculo fallido se espera antes de volver a encolarlo.
_FAILED_RECALC_COOLDOWN_S = 60.0

_LOGGER = logging.getLogger(__name__)
_T = TypeVar("_T")


@dataclass
class _Entry:
    """Valor guardado con su antigüedad, versión y ámbito."""

    value: Any
    created_at: float
    version: int
    scope: Hashable | None
    size: int


def _value_size(value: Any) -> int:
    """Tamaño aproximado del valor para el tope de memoria."""
    if isinstance(value, (bytes, bytearray)):
        return len(value)
    if isinstance(value, str):
        return len(value.encode("utf-8"))
    if isinstance(value, (set, frozenset, tuple, list)):
        return 16 + sum(_value_size(item) for item in value)
    if isinstance(value, dict):
        return 16 + sum(
            _value_size(key) + _value_size(item)
            for key, item in value.items()
        )
    return 64


class ReadCache:
    """Caché acotada, con caducidad, ámbitos y recálculo en segundo plano."""

    def __init__(
        self,
        max_bytes: int = DEFAULT_MAX_BYTES,
        clock: Callable[[], float] = time.monotonic,
        executor: Callable[[Callable[[], None]], None] | None = None,
    ) -> None:
        if max_bytes <= 0:
            raise ValueError("max_bytes debe ser mayor que 0")
        self._max_bytes = max_bytes
        self._clock = clock
        self._executor = executor
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._version = 0
        self._generation = 0
        self._global_invalidation = 0
        self._scope_invalidation: dict[Hashable | None, int] = {}
        self._failed_at: dict[tuple[Hashable | None, Hashable], float] = {}
        self._total_bytes = 0
        self._entries: OrderedDict[
            tuple[Hashable | None, Hashable], _Entry
        ] = OrderedDict()
        self._tasks: deque[
            tuple[
                tuple[Hashable | None, Hashable],
                Hashable | None,
                Callable[[], Any],
                int,
                int,
            ]
        ] = deque()
        self._scheduled: set[tuple[Hashable | None, Hashable]] = set()
        self._stopping = False
        self._thread: threading.Thread | None = None

    @property
    def version(self) -> int:
        """Versión actual de los datos."""
        with self._lock:
            return self._version

    def stats(self) -> dict:
        """Número de entradas y megabytes que ocupan ahora mismo."""
        with self._lock:
            return {
                "entries": len(self._entries),
                "mb": round(self._total_bytes / (1024 * 1024), 1),
            }

    def snapshot(self) -> tuple[int, int]:
        """Versión y generación actuales, para guardar un cálculo en lote."""
        with self._lock:
            return self._version, self._generation

    def bump(self) -> int:
        """Marca todas las entradas como viejas y devuelve la versión nueva.

        Las entradas no se borran: se siguen sirviendo mientras el hilo de
        trabajo las recalcula.
        """
        with self._lock:
            self._version += 1
            return self._version

    def invalidate_scope(self, scope: Hashable | None) -> None:
        """Borra solo las entradas y tareas de un ámbito."""
        with self._lock:
            self._generation += 1
            self._scope_invalidation[scope] = self._generation
            for entry_key, entry in list(self._entries.items()):
                if entry.scope == scope:
                    self._entries.pop(entry_key, None)
                    self._total_bytes -= entry.size
            self._drop_tasks_locked(scope)

    def invalidate_all(self) -> None:
        """Borra todas las entradas y empieza una versión nueva de los datos."""
        with self._lock:
            self._version += 1
            self._generation += 1
            self._global_invalidation = self._generation
            self._scope_invalidation.clear()
            self._entries.clear()
            self._total_bytes = 0
            self._tasks.clear()
            self._scheduled.clear()
            self._failed_at.clear()

    def _drop_tasks_locked(self, scope: Hashable | None) -> None:
        """Quita de la cola solo lo que pertenece a un ámbito."""
        self._tasks = deque(
            task for task in self._tasks if task[1] != scope
        )
        self._scheduled = {
            entry_key
            for entry_key in self._scheduled
            if entry_key[0] != scope
        }
        for entry_key in list(self._failed_at):
            if entry_key[0] == scope:
                del self._failed_at[entry_key]

    def _last_invalidation_locked(self, scope: Hashable | None) -> int:
        """Generación de la última invalidación dura que afecta al ámbito."""
        return max(
            self._global_invalidation,
            self._scope_invalidation.get(scope, 0),
        )

    def get_or_create(
        self,
        key: Hashable,
        ttl_s: float,
        factory: Callable[[], _T],
        scope: Hashable | None = None,
    ) -> _T:
        """Devuelve la entrada vigente o su valor viejo y encarga el nuevo.

        Si no hay ninguna entrada se calcula al momento con `factory`. Si la
        hay pero ha caducado o pertenece a una versión anterior, se devuelve
        tal cual y se encola su recálculo. La comprobación y el guardado van
        bajo el lock; el cálculo queda fuera, de modo que dos peticiones
        simultáneas pueden calcular la misma entrada.
        """
        if ttl_s <= 0:
            return factory()

        entry_key = (scope, key)
        with self._lock:
            version = self._version
            generation = self._generation
            entry = self._entries.get(entry_key)
            if entry is not None:
                self._entries.move_to_end(entry_key)
                if (
                    entry.version == version
                    and self._clock() - entry.created_at < ttl_s
                ):
                    return entry.value

        if entry is not None:
            self._schedule(
                entry_key, scope, factory, version, generation
            )
            return entry.value

        value = factory()

        with self._lock:
            # Si hubo un bump o una invalidación dura del ámbito mientras se
            # calculaba, el valor no se guarda: pertenece al estado anterior.
            if (
                self._version == version
                and self._last_invalidation_locked(scope) <= generation
            ):
                self._store(entry_key, scope, value, version)
        return value

    def put(
        self,
        key: Hashable,
        value: Any,
        scope: Hashable | None = None,
        snapshot: tuple[int, int] | None = None,
    ) -> bool:
        """Guarda un valor ya calculado (lo usa el precalentado)."""
        with self._lock:
            if self._stopping:
                return False
            if snapshot is not None:
                version, generation = snapshot
                if self._version != version:
                    return False
                if self._last_invalidation_locked(scope) > generation:
                    return False
            self._store((scope, key), scope, value, self._version)
            return True

    def close(self, timeout: float = 5.0) -> None:
        """Detiene el hilo de trabajo y deja de encolar recálculos."""
        with self._lock:
            self._stopping = True
            self._tasks.clear()
            self._scheduled.clear()
            self._wake.notify_all()
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)

    def _store(
        self,
        entry_key: tuple[Hashable | None, Hashable],
        scope: Hashable | None,
        value: Any,
        version: int,
    ) -> None:
        size = _value_size(value)
        self._failed_at.pop(entry_key, None)
        previous = self._entries.pop(entry_key, None)
        if previous is not None:
            self._total_bytes -= previous.size
        self._entries[entry_key] = _Entry(
            value=value,
            created_at=self._clock(),
            version=version,
            scope=scope,
            size=size,
        )
        self._total_bytes += size
        while self._over_limit():
            _, evicted = self._entries.popitem(last=False)
            self._total_bytes -= evicted.size

    def _over_limit(self) -> bool:
        return self._total_bytes > self._max_bytes

    def _schedule(
        self,
        entry_key: tuple[Hashable | None, Hashable],
        scope: Hashable | None,
        factory: Callable[[], Any],
        version: int,
        generation: int,
    ) -> None:
        with self._lock:
            if self._stopping or entry_key in self._scheduled:
                return
            failed_at = self._failed_at.get(entry_key)
            if failed_at is not None:
                if self._clock() - failed_at < _FAILED_RECALC_COOLDOWN_S:
                    return
                del self._failed_at[entry_key]
            self._scheduled.add(entry_key)
            task = (entry_key, scope, factory, version, generation)
            executor = self._executor
            if executor is None:
                self._tasks.append(task)
                self._ensure_worker_locked()
                self._wake.notify_all()
                return

        try:
            executor(lambda: self._run_task(*task))
        except Exception:
            _LOGGER.exception(
                "No se pudo encolar el recálculo de la caché de lectura"
            )
            with self._lock:
                self._scheduled.discard(entry_key)

    def _ensure_worker_locked(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._worker_loop,
            name="readcache",
            daemon=True,
        )
        self._thread.start()

    def _worker_loop(self) -> None:
        while True:
            with self._lock:
                while not self._tasks and not self._stopping:
                    self._wake.wait()
                if self._stopping and not self._tasks:
                    return
                task = self._tasks.popleft()
            self._run_task(*task)

    def _run_task(
        self,
        entry_key: tuple[Hashable | None, Hashable],
        scope: Hashable | None,
        factory: Callable[[], Any],
        version: int,
        generation: int,
    ) -> None:
        try:
            value = factory()
        except Exception:
            _LOGGER.exception(
                "No se pudo recalcular la caché de lectura de %r",
                entry_key,
            )
            with self._lock:
                self._failed_at[entry_key] = self._clock()
            return
        finally:
            with self._lock:
                self._scheduled.discard(entry_key)

        with self._lock:
            if (
                self._version == version
                and self._last_invalidation_locked(scope) <= generation
            ):
                self._store(entry_key, scope, value, version)
