# Arquitectura — La Redacción

## Objetivo y alcance
Hace: recoge con cadencia configurable las portadas (RSS y HTML) de una lista editable de periódicos
digitales; etiqueta cada titular nuevo con el modelo de chat que elija el administrador (OpenCode Go, Anthropic,
DeepSeek u OpenRouter; por defecto DeepSeek Flash en OpenCode Go) y calcula su
embedding (`qwen3-embedding-8b`, en OpenCode Go u OpenRouter); agrupa en una misma «historia» los titulares de
distintos medios sobre el mismo hecho; ordena las historias con una fórmula explicable (peso en las
portadas y frescura); ofrece dos vistas, «Portada» y «Deportes»; resumen diario, búsqueda,
comparativa de titulares por medio e histórico con purga. Cuentas con contraseña (03/12): una de
administrador que invita a las demás por correo; cada cuenta tiene sus periódicos y
sus pesos; sin cuenta se ve la web con los ajustes globales y sin poder cambiar nada.


No hace: descargar el texto completo de todos los artículos (solo lo extrae bajo demanda para las
historias candidatas de portada); registro abierto de cuentas; notificaciones; app móvil;
personalización por intereses ni vistas propias (retiradas el 22/12/2026,
`docs/modulos/simplificacion-2026-12-22.md`).

## Separación frontend / backend
El programa está en `app/`; las rutas de este documento parten de esa carpeta, salvo las de `docs/`.
- `backend/`: Python 3.12, FastAPI, SQLite. Expone **solo** la API REST JSON de `docs/API.md`
  (`/api/v1/...`). Ninguna plantilla HTML ni lógica de presentación.
- `frontend/`: web estática (HTML + CSS + JavaScript de módulos ES, sin framework ni compilación).
  Solo habla con la API. Nada del frontend conoce la base de datos ni la IA.
- El backend sirve la carpeta del frontend como estáticos en `/` por comodidad de despliegue
  (`LAREDACCION_FRONTEND_DIR`); se puede servir desde otro sitio sin tocar el backend.
- Cambiar el diseño entero = reescribir `frontend/` respetando `docs/API.md`.

## Módulos
La columna «Contrato» apunta a los documentos de diseño internos (`docs/modulos/`), que no forman parte de la versión pública.
| Módulo | Responsabilidad (una frase) | Nivel | Depende de | Contrato |
|---|---|---|---|---|
| `models` | Tipos de datos compartidos (dataclasses inmutables) | trivial | — | docs/modulos/models.md |
| `config` | Carga `config/*.yaml` y variables de entorno en objetos validados; aplica ajustes cambiados desde la web | trivial | models | docs/modulos/config.md |
| `storage` | Esquema SQLite y acceso a datos de noticias (fuentes, recogidas, artículos, historias, búsqueda, purga) | normal | models | docs/modulos/storage.md |
| `userdata` | Acceso a datos del usuario (ajustes, resúmenes, consumo IA) | normal | models, storage | docs/modulos/userdata.md |
| `ai_client` | Cliente de IA que enruta cada llamada al proveedor vigente (configuración en caliente): chat JSON, embeddings y registro de consumo | normal | models, ai_providers | docs/modulos/ai_client.md |
| `fetcher` | Descarga y analiza RSS y portadas HTML de una fuente y devuelve titulares normalizados | normal | models | docs/modulos/fetcher.md |
| `enricher` | Etiqueta en lote los artículos nuevos con la IA y guarda su embedding | normal | models, storage, ai_client | docs/modulos/enricher.md |
| `clusterer` | Asigna cada artículo etiquetado a una historia existente o nueva (embedding + IA en dudas) | normal | models, storage, ai_client | docs/modulos/clusterer.md |
| `ranker` | Puntúa y ordena historias (atención de los medios + trascendencia) y monta el feed de cada vista | normal | models, storage, userdata | docs/modulos/ranker.md |
| `relevance` | Puntúa con IA la trascendencia (0-10) de las historias candidatas a portada | normal | models, storage, ai_client, ranker | docs/modulos/orden-importancia-2026-12-26.md |
| `movement` | Guarda en cuántas portadas está cada historia y detecta las que suben deprisa | normal | models, ranker | docs/modulos/portada-asuntos-cambios-2026-12-26.md |
| `facts` | Marca con IA, en dos pasadas, las historias que cuentan un hecho nuevo con fuente | normal | models, storage, ai_client, outlook, summaries | docs/modulos/mirada-criterio-2026-12-26.md |
| `outlook` | «Lo que casi nadie cuenta» y «El termómetro», sin IA | normal | models, storage, ranker, serialize, photo_priority | docs/modulos/mirada-criterio-2026-12-26.md |
| `criteria` | «Tu criterio»: parejas para votar y peso sugerido de la trascendencia | normal | models, storage, ranker, summaries | docs/modulos/mirada-criterio-2026-12-26.md |
| `digest` | Genera el resumen diario con la IA a partir de las historias mejor puntuadas | trivial | models, userdata, ai_client, ranker | docs/modulos/digest.md |
| `estilete` | Núcleo de Auténtico Estilete integrado: extracción de artículos, prompts de redacción y fidelidad | complejo | — | docs/modulos/redaccion-autentico-estilete.md |
| `redaccion` | Redacta titular, entradilla y cuerpo de las 80 primeras historias de Portada fusionando fuentes y cachea el resultado | normal | models, storage, ai_client, ranker, estilete | docs/modulos/redaccion-autentico-estilete.md |
| `pipeline` | Ciclo en segundo plano: recoger fuentes vencidas → etiquetar → agrupar → resumen → purga | normal | todos los anteriores | docs/modulos/pipeline.md |
| `accounts` | Cuentas, contraseñas (scrypt), sesiones e invitaciones | normal | models, storage | docs/modulos/ampliacion-2026-12-03.md (A1) |
| `mailer` | Envía por SMTP el correo de invitación; sin configuración, no envía y lo dice | trivial | — | docs/modulos/ampliacion-2026-12-03.md (A2) |
| `ai_providers` | Adaptadores de los cuatro proveedores: listado de modelos en vivo, chat, embeddings y coste por llamada | normal | models | docs/modulos/ai_providers.md |
| `account` | Medidores de cada proveedor (ventanas de OpenCode Go, saldo de DeepSeek y OpenRouter, presupuesto del mes) | normal | models | docs/modulos/ampliacion-2026-12-03e.md (A4) |
| `opinion` | Artículos de opinión de la ventana, con nota y tope por medio | normal | models, storage | docs/modulos/opinion.md |
| `debates` | Agrupa columnas, deduce posturas y arma la página de Opinión (temas, viñetas y sueltos) | normal | models, storage, opinion_kinds | docs/modulos/opinion-debates-2026-12-23.md |
| `editorial` | Lista paginada de todos los editoriales identificados en las descargas | normal | models, storage | docs/modulos/editorial.md |
| `api` | Aplicación FastAPI que expone `docs/API.md` y sirve el frontend | normal | todos salvo fetcher | docs/modulos/api.md |
| `frontend` | Web: feed por vistas, detalle comparado, búsqueda, ajustes, estado | normal | API (HTTP) | docs/modulos/frontend.md + docs/UI.md |

## Orden de implementación
1. `models`.
2. `config`, `storage`, `ai_client`, `fetcher` (independientes entre sí).
3. `userdata`, `enricher`, `clusterer`.
4. `ranker`, después `digest`.
5. `pipeline`, después `api`.
6. `frontend` (necesita `docs/API.md` y `docs/UI.md`; puede ir en paralelo desde el paso 2).
Sin dependencias circulares.

## Tabla de dependencias (firmas exactas que un módulo usa de otro)
| Usa | Proveedor | Firma |
|---|---|---|
| config, storage, userdata, ai_client, fetcher, enricher, clusterer, ranker, digest, pipeline, api | models | dataclasses de docs/modulos/models.md |
| userdata | storage | `storage.connect(db_path: Path) -> sqlite3.Connection` (solo en pruebas) |
| enricher | storage | `pending_enrichment(conn, limit: int, max_attempts: int) -> list[Article]`; `save_enrichment(conn, items: Sequence[Enrichment]) -> None`; `mark_enrichment_failed(conn, article_ids: Sequence[int]) -> None` |
| enricher, clusterer, digest | ai_client | `AIClient.chat_json(kind: str, system: str, user: str, max_tokens: int = 8000) -> dict`; `AIClient.embed(kind: str, texts: Sequence[str]) -> np.ndarray` |
| clusterer | storage | `unclustered(conn, limit: int) -> list[Article]`; `recent_members(conn, since: datetime) -> list[StoryMember]`; `close_stories(conn, story_ids, now) -> None`; `create_story(conn, article: Article) -> int`; `assign_story(conn, article_id: int, story_id: int) -> None` |
| ranker | storage | `stories_for_feed(conn, since: datetime, categories: set[str] \| None) -> list[StoryBundle]`; `story_detail(conn, story_id: int) -> StoryBundle` |
| digest | ranker | `build_feed(conn, settings: Settings, view_key: str, now: datetime, limit: int, offset: int) -> list[RankedStory]` |
| digest | userdata | `save_digest(conn, day: date, text: str) -> Digest`; `latest_digest(conn) -> Digest \| None` |
| pipeline | storage | `connect(db_path)`; `sync_sources(conn, sources: Sequence[SourceDef]) -> None`; `list_sources(conn) -> list[SourceRow]`; `last_attempts(conn) -> dict[str, datetime]`; `record_fetch(conn, source_id: str, outcome: FetchOutcome, now: datetime) -> list[int]`; `purge(conn, before: datetime) -> int` |
| pipeline | fetcher | `fetch_author(client, url: str) -> str \| None` |
| pipeline | storage | `articles_missing_author(conn, limit: int) -> list[Article]`; `set_author(conn, article_id: int, author: str \| None) -> None` |
| api | editorial | `build_editorials(conn, limit: int, offset: int, excluded: frozenset[str] = frozenset()) -> dict` |
| editorial | storage | `editorial_articles(conn, limit: int, offset: int, excluded: frozenset[str] = frozenset()) -> tuple[list[tuple[Article, str]], int]` |
| api | storage | `source_front(conn, source_id: str) -> tuple[datetime \| None, list[tuple[Article, int \| None, int \| None]]]` |
| api | userdata | `ai_usage_report(conn, now: datetime) -> UsageReport` |
| api | account | `fetch_meters(provider, api_key, client, now, …) -> ProviderMeters` (detalle en docs/modulos/account.md) |
| pipeline | userdata | `get_overrides(conn) -> dict`; `latest_digest(conn) -> Digest \| None` |
| api (main) | userdata | `record_ai_usage(conn, rec: UsageRecord) -> None` |
| pipeline | config | `apply_overrides(settings: Settings, overrides: dict) -> Settings` |
| pipeline | fetcher | `fetch_source(source: SourceRow, client: httpx.Client, min_title_len: int) -> FetchOutcome` |
| pipeline | enricher | `enrich_pending(conn, ai: AIClient, batch_size: int, max_attempts: int) -> EnrichStats` |
| pipeline | clusterer | `cluster_pending(conn, ai: AIClient, params: ClusterParams, now: datetime) -> ClusterStats` |
| pipeline | digest | `digest_due(now: datetime, digest_hour: int, latest: Digest \| None) -> bool`; `generate_digest(conn, ai: AIClient, settings: Settings, now: datetime) -> Digest` |
| api | pipeline | `Pipeline.trigger() -> None`; `Pipeline.last_report -> CycleReport \| None`; `Pipeline.settings() -> Settings` |
| api | ranker | `build_feed(...)` (arriba); `story_view(conn, settings: Settings, story_id: int, now: datetime) -> RankedStory` |
| api | storage | `list_sources(conn)`; `update_source(conn, source_id: str, enabled: bool \| None, cadence_min: int \| None) -> SourceRow`; `search(conn, q: str, limit: int) -> list[Article]`; `source_status(conn) -> list[SourceStatus]`; `pending_count(conn) -> int` |
| api | userdata | `get_overrides`; `set_overrides(conn, overrides: dict) -> None`; `latest_digest`; `ai_usage_summary(conn, now: datetime) -> UsageSummary` |
| api | views | `create_view(conn, ai: AIClient, name: str, description: str, params: ViewParams, since: datetime) -> View` |
| api | digest | `generate_digest(...)` |
| api | config | `apply_overrides`, `settings_to_dict(settings: Settings) -> dict` |
| redaccion | ranker | `build_feed(conn, settings, view_key, now, limit, offset, …) -> list[RankedStory]` |
| redaccion | storage | `story_redactions`, `story_redaction`, `save_story_redaction`, `mark_story_redaction_failed`, `article_text`, `article_texts`, `save_article_text`, `mark_article_text_error` (detalle en docs/modulos/redaccion-autentico-estilete.md) |
| redaccion | ai_client | `chat_json("redaccion", system, user, max_tokens=…)` |
| pipeline | redaccion | `process_pending(conn, ai, settings, now, fetch_html=…) -> RedaccionStats` |
| api, archive | storage | `story_redactions(conn, story_ids)` para añadir la redacción al JSON y a las fotos |

## Integración
Punto de entrada: `python -m laredaccion.main` (dentro de `backend/`): carga configuración, abre
la base, arranca `Pipeline` en un hilo y sirve FastAPI con uvicorn (un solo proceso, un solo worker).
Configuración:
- `config/sources.yaml`: catálogo de periódicos (id, nombre, categoría, portada, RSS, selector opcional).
  Es el catálogo inicial: el administrador añade y quita periódicos desde Administración → Periódicos.
  `discovery.py` descubre sin IA cómo leer uno nuevo (RSS anunciado o en rutas habituales, portada
  legible); la tabla `sources` manda (`origin` config|panel, `removed`), y un periódico quitado no
  vuelve al reiniciar aunque siga en el yaml.
- `config/settings.yaml`: valores por defecto (cadencia 30 min, pesos, umbrales, retención 30 días,
   hora del resumen 7, parámetros de IA, y `fetch.max_bytes` = 5 MiB y `fetch.total_timeout_s` = 30 s
   para la red saliente hacia terceros). Lo que el administrador cambia en la web se guarda en la tabla
   `settings` y pisa al YAML (`config.apply_overrides`).
- Motor de IA: proveedor y modelo de chat, proveedor de embeddings, claves y presupuesto se guardan desde
  Administración → Motor de IA (tablas `ai_config` y `ai_keys`); sin clave la app arranca con la IA parada.
- Entorno: claves opcionales `LAREDACCION_AI_KEY` (OpenCode Go), `LAREDACCION_ANTHROPIC_KEY`,
  `LAREDACCION_DEEPSEEK_KEY`, `LAREDACCION_OPENROUTER_KEY` (la de la web manda), `LAREDACCION_AI_DISABLED=1`, `LAREDACCION_COLLECTION_DISABLED=1` (no arranca la recogida: copia beta que solo lee), `LAREDACCION_DATA_DIR`
  (por defecto `./data`), `LAREDACCION_CONFIG_DIR` (por defecto `../config` relativo a `backend/`),
  `LAREDACCION_FRONTEND_DIR` (por defecto `../frontend`), `LAREDACCION_PORT` (por defecto 8098).
  De seguridad: `LAREDACCION_ALLOW_PRIVATE_FETCH` (por defecto `0`: bloquea destinos de red local;
  `1` permite leer medios internos) y `LAREDACCION_TRUSTED_PROXIES` (IPs de proxy de confianza para
  `uvicorn`; por defecto `127.0.0.1`). `LAREDACCION_SECRET_KEY` (64 hex) cifra las claves guardadas;
  si falta, se genera `secret.key` en el directorio de datos con permisos 0600.
Pruebas de integración previstas (sin red, con `httpx.MockTransport` y fixtures reales guardados):
1. Ciclo completo con 3 fuentes simuladas → artículos, etiquetas, historias, feed «general» no vacío.
2. La misma noticia en 2 medios termina en la misma historia; `GET /stories/{id}` devuelve ambos titulares.
3. Fuente que falla (500) no impide el resto; aparece en `/status` con su error.
4. IA caída: artículos quedan pendientes y se reintentan; el feed general sigue funcionando.
5. Purga elimina lo anterior a la retención y las historias vacías.

## Interfaz de usuario
Diseño gráfico y estados: `docs/UI.md` (rol `grafico`). Pantallas: Feed (pestañas de vistas),
Detalle de historia (titulares lado a lado), Búsqueda, Resumen del día, menú privado flotante (`js/adminmenu.js`, solo con sesión), Ajustes (cadencia,
pesos, periódicos), Estado (fuentes, consumo IA).

## Decisiones de diseño
- Código síncrono (httpx síncrono, hilo de fondo para el ciclo) — más simple de escribir y probar que asyncio; el volumen (43 fuentes de serie cada 30 min) no lo necesita.
- La IA etiqueta y agrupa una vez por artículo; el orden lo da una fórmula explicable — patrón de feeds.fun/Dibao; evita llamar a la IA por cada vista de página.
- DeepSeek con `thinking: {"type": "disabled"}` — medido 26/11: 40 titulares en 9 s y 0,00126 $ de cuota, frente a 44 s y 0,0054 $ con razonamiento, mismo resultado útil.
- Embeddings de 1024 dimensiones (`dimensions: 1024`) — medido: misma latencia que 4096 y 4 veces menos espacio.
- Temas de una lista cerrada (no texto libre) — Deportes, Opinión y los filtros necesitan claves estables.
- Medios deportivos (`category: deportes`, Marca y As) fuera de «Portada»; tienen su vista «Deportes» por decisión de diseño.
- El País y As: solo RSS (su portada HTML devuelve 403); Público y Vozpópuli: solo portada HTML (sin RSS válido) — comprobado el 26/11.
- Un solo proceso y un solo worker de uvicorn: el ciclo vive en el mismo proceso que la web.
