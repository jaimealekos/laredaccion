# API de La Redacción — v1

Contrato entre backend y frontend. Todo JSON UTF-8. Prefijo `/api/v1`. Fechas ISO 8601 con zona
(`2026-11-26T10:00:00+00:00`). Errores: `{"error": "<mensaje en castellano>"}` con 400 (petición
inválida), 401 (hace falta sesión), 403 (hace falta administrador), 404 (no existe), 429 (demasiados
intentos) y 503 (IA desactivada o caída cuando la operación la necesita).

## Sesión

Cookie `lr_session` (HttpOnly, SameSite=Lax, Path=/, 30 días; `Secure` si la petición llegó por
HTTPS o `LAREDACCION_PUBLIC_URL` empieza por `https://`). El navegador la manda sola en peticiones
del mismo origen. Las respuestas llevan CSP sin terceros, `nosniff`, `no-referrer`, `DENY` y
`Permissions-Policy`; `Strict-Transport-Security` solo cuando la petición llegó por HTTPS.

```
User = {"id": int, "username": str, "email": str, "is_admin": bool}
Account = User + {"created_at": str, "active": bool, "invite_expires": str|null}
```
`active` = ya tiene contraseña. `invite_expires` solo tiene fecha si hay una invitación vigente.

## Tipos
```
Article = {
  "id": int, "source_id": str, "source_name": str, "title": str, "summary": str|null,
  "url": str, "image": str|null, "section": str|null, "published_at": str|null,
  "first_seen": str, "source_first_seen": str,  // hora del medio en la historia
  "topic": str|null, "topic_label": str|null, "kind": str|null,
  "kind_label": str|null, "scope": str|null, "entities": [str], "position": int|null, "story_id": int|null,
  "author": str|null,             // firma tal como la da el medio; null si no se conoce
  "ideology": str|null,           // línea ideológica del medio
  "title_changed": bool,
  "title_versions": [{"title": str, "seen_at": str}]  // solo si title_changed
}
Story = {
  "id": int, "title": str, "score": float, "first_seen": str, "updated_at": str,
  "n_sources": int, "sources": [{"id": str, "name": str}],
  "explanation": [{"label": str, "value": float}],
  "lead": Article,                 // artículo principal (menor posición en portada)
  "articles": [Article],           // todos, lead incluido, ordenados por posición
  "summary": str|null,             // entradilla completa de uno de los medios (no cortada con «[…]»)
  "generated_title": {"text": str, "generated_at": str}|null,  // titular reescrito por IA
  "redaccion": {"headline": str, "standfirst": str, "paragraphs": [str],
                "sources": [{"source_id": str, "name": str}],  // periódicos usados
                "created_at": str, "updated_at": str}|null,    // redacción propia fusionando fuentes
  "cadence_min": int               // ciclo de recogida con el que se calculan las horas
}
// Si `redaccion` existe, su headline y standfirst son los visibles; title, summary y
// generated_title quedan como respaldo. En la ficha se muestra el cuerpo redactado
// y debajo se conservan los artículos y titulares de cada medio.
// Cada Article trae "first_seen" y "source_first_seen"; la ficha ordena los medios
// por esa hora (1.º, 2.º… hasta el último).
Coverage = [{"ideology": str|null, "label": str,
             "present": [{"source_id": str, "source_name": str}],
             "absent": [{"source_id": str, "source_name": str}]}]
View = {"key": str, "name": str, "description": str, "builtin": bool}
Source = {"id": str, "name": str, "category": "general"|"deportes", "home_url": str,
          "rss_urls": [str], "wp_json_urls": [str], "scrape_home": bool,
          "origin": "config"|"panel",
          "enabled": bool, "cadence_min": int|null,
          "ideology": str|null, "ideology_label": str,  // «Sin asignar» si null
          "in_feed": bool,              // solo con sesión
          "proxy_mode": "direct"|"auto"|"always",  // solo administrador
          "proxy_until": str|null}      // solo administrador; fin de la ventana por proxy

Discovery = {"id": str, "name": str, "home_url": str, "rss_urls": [str],
             "scrape_home": bool, "home_items": int, "rss_items": int,
             "sample": [str], "notes": [str], "needs_proxy": bool}
```
Líneas ideológicas (`ideology`): `izquierda`, `centroizquierda`, `centro`, `centroderecha` y
`derecha`; `null` = sin asignar (rótulo «Sin asignar»).

`title_changed` es cierto cuando el medio del origen inicial cambió su titular alguna vez.
`title_versions` trae las versiones de ese origen, de la más antigua a la más reciente. Si hay
más de una versión de una vía distinta, no cuenta como cambio del titular del artículo.

`generated_title` es el titular escrito por IA a partir de los titulares de todos los medios del
grupo; `null` si la historia aún no tiene uno. `title` sigue siendo el titular del primer medio.

`image` se sirve `null` si la URL guardada no empieza por `http(s)` o si es una imagen genérica
(repetida en varios artículos distintos recientes).

## Autenticación

- `GET /api/v1/session` → `{"user": User|null, "ai_enabled": bool, "last_update": str|null}`. Pública.
  `last_update` = `finished` del último ciclo terminado.
- `POST /api/v1/auth/login` cuerpo `{"login": str, "password": str}` (`login` = usuario o correo, sin
  distinguir mayúsculas) → `{"user": User}` y pone la cookie. 401 `{"error": "Usuario o contraseña
  incorrectos"}` (mismo mensaje exista o no el usuario, o si aún no tiene contraseña). El bloqueo
  del mismo `login` crece con los fallos: 5 fallos → 1 min, 10 → 15 min, 20 → 1 h (429 con
  `{"error": "Demasiados intentos; espera ..."}`). Además, una misma IP con 20 fallos en 15 min
  queda bloqueada 15 min. Un acierto pone a cero el contador de ese `login`.
- `POST /api/v1/auth/logout` → 204, borra la sesión y la cookie. Sin sesión, también 204.
- `POST /api/v1/auth/password` cuerpo `{"current": str, "new": str}` → 204. 401 sin sesión; 400
  «La contraseña actual no es correcta»; 400 si `new` tiene menos de 10 caracteres. Las demás sesiones
  del usuario se cierran.
- `POST /api/v1/auth/invite/check` cuerpo `{"token": str}` → `{"username": str, "email": str}`; 404
  `{"error": "La invitación no existe o ha caducado"}`. El token no viaja en la URL: el frontend lo
  lee del fragmento `#/invitacion/<token>` y lo manda en el cuerpo.
- `POST /api/v1/auth/invite` cuerpo `{"token": str, "password": str}` → `{"user": User}`: fija la
  contraseña, anula la invitación (de forma atómica: solo vale una vez) y abre sesión (cookie).
  404 como arriba; 400 si la contraseña tiene menos de 10 caracteres. Cierra las sesiones abiertas
  de esa cuenta.

## Cuentas (solo administrador)

- `GET /api/v1/users` → `{"items": [Account]}`, por `created_at`.
- `POST /api/v1/users` cuerpo `{"username": str, "email": str}` → 201
  `{"user": Account, "invite_url": str, "email_sent": bool, "email_error": str|null}`. 400 si el
  usuario (3-32 caracteres `[a-z0-9._-]`, se guarda en minúsculas) o el correo (debe tener `@` y un
  punto tras ella) no son válidos o ya existen. La cuenta nueva no es administradora.
- `POST /api/v1/users/<id>/invite` → `{"invite_url": str, "email_sent": bool,
  "email_error": str|null}`: nueva invitación (anula la anterior). Vale también para una cuenta activa
  (restablecer contraseña: la vieja sigue valiendo hasta que se use la invitación). 404 si no existe.
  `invite_url` es `<PUBLIC_URL>/#/invitacion/<token>`. Si el correo no sale, la API devuelve igualmente
  el enlace y el motivo en `email_error`.

## Correo (solo administrador)

La configuración guardada desde la web manda sobre las variables `LAREDACCION_SMTP_*`; sin ella,
las invitaciones y las pruebas usan el entorno. La clave de aplicación nunca se devuelve por la API.

- `GET /api/v1/mail` → `{"address": str|null, "configured": bool, "source": "web"|"entorno"|null,
  "updated_at": str|null}`. `address` es la cuenta de Gmail guardada o, con el entorno, su remitente.
- `PUT /api/v1/mail` cuerpo `{"address": str, "app_password": str}` → como GET. `address` se guarda en
  minúsculas y debe ser un correo bien escrito, de cualquier dominio (Gmail o Google Workspace;
  el servidor es siempre `smtp.gmail.com`); si no, 400 «Escribe un correo válido, p. ej. avisos@tudominio.es». A `app_password` se le quitan los espacios y debe quedar en 16 letras a-z; si no, 400
  «La clave de aplicación de Gmail tiene 16 letras». Con `app_password` vacío y la misma dirección ya
  guardada se conserva la clave anterior; para cambiar de dirección hace falta una clave nueva.
- `DELETE /api/v1/mail` → 204. Borra la configuración de la web; si hay entorno, vuelve a usarse.
- `POST /api/v1/mail/test` → `{"sent": bool, "error": str|null, "to": str}`: envía un correo de prueba
  («Prueba de correo de La Redacción») a la dirección de la cuenta del administrador que lo pide. Sin
  configuración, `sent: false` con el motivo en `error`. Un fallo de autenticación de Gmail devuelve
  el mensaje que pide revisar la verificación en dos pasos y la clave de aplicación (16 letras).

## Proxy (solo administrador)

Proxy de descarga para los medios que bloquean la IP del servidor. La contraseña se guarda cifrada
y nunca vuelve por la API: solo `has_password` y sus dos últimos caracteres.

- `GET /api/v1/proxy` → `{"url": str|null, "username": str|null, "has_password": bool,
  "password_hint": str|null, "enabled": bool, "health": {"last_ok_at": str|null,
  "last_error_at": str|null, "last_error": str|null, "last_latency_ms": int|null, "uses_24h": int}}`.
- `PUT /api/v1/proxy` cuerpo `{"url": str, "username": str|null, "password"?: str, "enabled": bool}`
  → como GET. La dirección debe ser `http://` o `https://`, con host y puerto, sin usuario ni
  contraseña en la URL; si no, 400 con el motivo en castellano. Si `password` se omite se conserva
  la guardada; con `""` se borra.
- `DELETE /api/v1/proxy` → 204. Borra el proxy y su salud guardada.
- `POST /api/v1/proxy/test` cuerpo `{"url"?: str}` → `{"ok": bool, "status": int|null,
  "latency_ms": int|null, "error": str|null}`. Descarga por el proxy esa URL o, sin ella, la portada
  del primer medio activo. Errores claros: «El proxy no responde», «Usuario o contraseña del proxy
  incorrectos (407)» y «El proxy rechaza ese destino». Cada prueba actualiza la salud.

Modo por medio (`proxy_mode`): `direct` no usa el proxy; `always` solo descarga por él (sin proxy
configurado falla con «El medio está en "siempre por proxy" y no hay proxy configurado»); `auto`
prueba directo y, si falla por bloqueo o red (HTTP 401, 403, 407, 429, 451 o 503, conexión, TLS o
tiempo agotado), reintenta por el proxy. Tras dos fallos directos seguidos el medio va por el proxy
seis horas (`proxy_until`). La respuesta de `discover` avisa con `needs_proxy` si solo se pudo leer
por el proxy. En `GET /monitor`, la luz `proxy` resume su salud y `kpis.proxy_uses_24h` cuenta las
descargas por proxy en 24 h; `sources[].timeline[].proxy` marca cuáles pasaron por él.

## Permisos

| Endpoint | Quién |
|---|---|
| `GET views, stories, stories/<id>, search, opinion, sources, sources/<id>/front, archive, archive/<id>, ranking, weekly, weekly/latest, weekly/<day>, digest/latest, digests, digests/<day>, session` | todos |
| `POST api-requests` | todos (3 por hora y IP) |
| `GET /api/public/v1/stories` y `GET /api/public/v1/rss` | con clave `X-API-Key` o `?key=` de un cliente aprobado (600 peticiones por hora) |
| `GET /stories?view=para-mi` o una vista `v<id>` | con sesión; la vista personalizada debe ser suya (si no, 404). Sin sesión, 401 |
| `POST events`, `GET interest`, `GET settings` (sin sesión: 401), `PATCH settings` (claves de usuario), `GET/PUT me/sources`, `POST views`, `DELETE views/<key>` (solo las suyas; ajena → 404) | con sesión |
| `GET ai/usage`, `ai/account`, `ai/config`, `ai/providers/<provider>/models`; `PUT ai/config`; `PUT/DELETE ai/keys/<provider>`; `status`; `PATCH sources/<id>`; `POST sources/discover`, `POST sources`, `DELETE sources/<id>`; `PATCH settings` (claves de administrador); `POST cycle`; `users`; `GET/PUT/DELETE mail` y `POST mail/test`; `GET/PUT/DELETE proxy` y `POST proxy/test`; `api-clients` y `api-clients/<id>/approve|reject|revoke`; `GET/PUT/DELETE x` y `DELETE x/queue/<id>` | administrador |

Sin sesión, el feed usa los ajustes globales y ningún perfil de interés («perfil equilibrado»).
`GET /views` sin sesión devuelve solo `general` y `deportes`; con sesión, las tres fijas y sus vistas.

## API pública

La API pública sirve grupos de historias (dos o más medios distintos), sin datos de usuarios. Las
claves se piden desde `#/api` y se aprueban en Administración → Accesos API. Se guarda solo su hash
SHA-256 y una pista de los 4 últimos caracteres; la clave en claro se devuelve una única vez al
aprobar. La clave viaja en la cabecera `X-API-Key` o, para los lectores RSS, en `?key=`. Sin clave o
con una clave inválida → 401. Cada respuesta pública lleva `Cache-Control: no-store` y no pasa por la
caché de usuario. Límite por clave: `public_api_rate_per_hour` (600 por defecto); pasado → 429 «Has
pasado el límite de N peticiones por hora».

```
PublicStory = {
  "id": int, "title": str,                  // titular de la redacción, generado o del primer medio
  "summary": str|null,                      // entradilla redactada si existe
  "generated": bool, "first_seen": str, "updated_at": str,
  "n_sources": int, "url": str,             // <PUBLIC_URL>/#/historia/<id>
  "articles": [{"source_id": str, "source_name": str, "title": str, "url": str, "first_seen": str}]
}
ApiClient = {"id": int, "name": str, "email": str, "purpose": str,
             "status": "pending"|"approved"|"rejected"|"revoked",
             "key_hint": str|null, "created_at": str, "decided_at": str|null,
             "last_used_at": str|null, "requests": int}
```

- `POST /api/v1/api-requests` cuerpo `{"name": str, "email": str, "purpose": str}` → 201
  `{"status": "pending"}`. Público. Nombre 2-80, correo válido y propósito 10-1000; si no, 400. Con
  SMTP, avisa al administrador («Nueva solicitud de acceso a la API»); si el correo falla, la
  solicitud se guarda igual y solo queda en el log. Máximo 3 solicitudes nuevas por IP y hora; pasado
  → 429.
- `GET /api/v1/api-clients` (solo administrador) → `{"items": [ApiClient]}`, con las pendientes
  primero y después las más recientes. Nunca incluye el hash.
- `POST /api/v1/api-clients/<id>/approve` (solo administrador) → `{"key": str, "emailed": bool}`. Solo
  vale para una solicitud `pending`; si no existe → 404 y si ya no está pendiente → 409. Con SMTP
  manda la clave al solicitante; `emailed` dice si salió.
- `POST /api/v1/api-clients/<id>/reject` (solo administrador) → `ApiClient`. Solo `pending`; 404/409.
- `POST /api/v1/api-clients/<id>/revoke` (solo administrador) → `ApiClient`. Solo `approved`; 404/409.
- `GET /api/public/v1/stories?from=YYYY-MM-DD&to=YYYY-MM-DD&q=&limit=50&offset=0` → `{"items":
  [PublicStory]}`. `limit` 1..200. `from` por defecto ayer y `to` hoy, en días de Madrid, por
  `first_seen` de la historia. 400 si `from > to` o el rango pasa de 31 días. Solo grupos. `q`
  busca palabras en el titular de la redacción, en el generado o en cualquier titular de la historia. Orden por
  `first_seen` desc.
- `GET /api/public/v1/rss?key=&q=` → RSS 2.0 (`application/rss+xml; charset=utf-8`) con las 50
  historias más recientes y el mismo filtro `q`. Cada `item` lleva `title`, `link`, `guid`
  (`laredaccion-story-<id>`, `isPermaLink="false"`), `pubDate` y `description` con la entradilla
  redactada (si existe) y la lista de medios y enlaces (HTML escapado).

## Lectura
- `GET /api/v1/views` → `{"items": [View]}`: primero las fijas
  (`general` «Portada», `deportes` «Deportes», `para-mi` «Para mí»), después las personalizadas (`v<id>`).
  `deportes` = historias cuyo tema más frecuente es `deportes`, de cualquier medio y ordenadas como
  Portada (sin interés).
- `GET /api/v1/stories?view=<key>&limit=<1..100, def 40>&offset=<def 0>` → `{"items": [Story], "view": View}`.
  404 si la vista no existe o no es de la cuenta; 401 si la vista pide sesión y no la hay. Las historias
  y artículos de opinión (`kind=opinion`, URL `/opinion/` o sección «Opinión») no salen en ninguna
  vista del feed: van solo a `GET /opinion`. El resumen semanal tampoco incluye historias solo de opinión.
- `GET /api/v1/stories/<id>` → `Story` (comparativa de titulares: `articles` trae los de todos los
  medios) más `"coverage": Coverage`: medios presentes y ausentes por línea ideológica de la misma
  categoría que la historia (`deportes` si es deportiva, si no `general`). En el orden de las líneas,
  con «Sin asignar» al final; se omiten las líneas sin medios presentes ni ausentes. 404.
- `GET /api/v1/search?q=<texto>&limit=<1..200, def 50>` → `{"items": [Article]}`. `q` vacío → `{"items": []}`.
  Con sesión, no devuelve artículos de los medios que la cuenta ha excluido.
- `GET /api/v1/opinion?limit=<1..100, def 40>` → `{"items": [Article + "score": float]}`: artículos
  de opinión de los últimos `opinion_window_hours`, los de mejor nota primero y como máximo
  `opinion_per_source_max` por medio. `position` es la mejor posición del artículo en la portada de
  su medio dentro de la ventana; `null` si solo apareció en el RSS. 400 si `limit` está fuera de rango.
  Con sesión, no incluye los medios que la cuenta ha excluido.
- `GET /api/v1/sources/<id>/front` → `{"source": {"id", "name", "category", "home_url",
  "ideology", "ideology_label"}, "fetched_at": str|null, "items": [Article + "heading_level":
  int|null]}`: la última recogida correcta
  de ese medio, en orden de portada (`position` ascendente, sin posición al final, después por `id`).
  Con `?at=<ISO con zona>`, la última recogida correcta con `ts <= at`; sin recogida hasta esa hora,
  `fetched_at` null e `items` vacío. `at` mal formado o sin zona → 400. Sin recogida correcta:
  `fetched_at` null e `items` vacío. 404 si el medio no existe.
- `GET /api/v1/archive` → `{"items": [{"id": int, "slot": str, "taken_at": str}]}`, más reciente
  primero. `slot` es la hora de la foto en ISO con zona de Madrid.
- `GET /api/v1/archive/<id>` → `{"id", "slot", "taken_at", "items": [Story]}`. 404 si no existe.
- `GET /api/v1/ranking?period=week|month&offset=0..12` → `{"period": str, "start": "YYYY-MM-DD",
  "end": "YYYY-MM-DD", "label": str, "cadence_min": int, "items": [{"source_id", "source_name",
  "ideology", "published", "title_changes"}]}`. Pública. Periodo natural en hora de
  Madrid: semana de lunes a domingo o mes; `offset` 0 = el actual, 1 = el anterior, hasta 12. Por
  medio no quitado: artículos con `first_seen` en el periodo y versiones nuevas de titulares con
  `seen_at` en el periodo. Orden por `published` desc. `label`:
  «Semana del 7 al 13 de diciembre», «Diciembre de 2026». 400 si `period` u `offset` no son válidos.
  Se cachea con la caché de lectura y se invalida con los cambios de administración.
- `GET /api/v1/ai/usage` → ver «Consumo de IA».
- `GET /api/v1/ai/account` → ver «Cuenta de IA».
- `GET /api/v1/digest/latest` → `{"day": "2026-11-26", "text": "<markdown>", "created_at": str,
  "detail": [{"title": str|null, "items": [{"text": str, "articles": [{"source_name", "title",
  "summary", "url"}]}]}] | null}` o 404. `detail` es null en los resúmenes antiguos.
- `GET /api/v1/digests` → `{"items": [{"day": "YYYY-MM-DD", "created_at": str}]}`, más reciente primero.
- `GET /api/v1/digests/<day>` → mismo objeto que `GET /digest/latest`; 404 si no hay resumen ese día;
  400 si `day` no es una fecha `YYYY-MM-DD`.
- `GET /api/v1/interest` → `{"weights": [{"key": str, "label": str, "value": float}], "updated_at": str|null}`
  (los 30 de mayor |valor| de la cuenta).
- `GET /api/v1/status` → `{
    "last_cycle": {"started": str, "finished": str, "fetched": [str], "failed": [str],
                   "new_articles": int, "errors": [str]} | null,
    "sources": [{"id", "name", "enabled", "last_attempt", "last_ok", "last_error", "last_items"}],
    "pending_ai": int, "ai_enabled": bool,
    "ai_usage": {"today": {kind: usd}, "month": {kind: usd}, "calls_today": int} }`
- `GET /api/v1/monitor` (solo administrador; 403 sin serlo, 401 sin sesión) → informe del monitor:
  `{"generated_at": str, "overall": {"level": "ok"|"warn"|"error", "title": str, "summary": str},
  "lights": [{"key", "label", "level", "detail"}], "kpis": {...}, "sources": [...], "hourly": [...],
  "cycles": [...], "ai": {...}, "cache": {"entries": int, "mb": float}}`. Los niveles son `ok`,
  `warn`, `error` y `off` (desactivado). Las luces son `recogida`, `periodicos`, `ia`, `gasto` y
  `proxy`; la global no cuenta las que están en `off`. `sources` incluye los medios no quitados
  ordenados por gravedad y nombre, con `proxy_mode`, `proxy_until` y `timeline` de las últimas 24 h
  de más antiguo a más reciente; cada intento lleva `proxy: bool`. `kpis.proxy_uses_24h` cuenta las
  descargas por proxy en 24 h. Al terminar cada ciclo, si un medio o el proxy pasa a `error` (o
  vuelve a `ok` tras un aviso) se manda un correo a los administradores con dirección, con un
  enfriamiento por clave de `monitor.alert_cooldown_hours`; se desactiva con `alerts_email`. `hourly` trae
  24 horas UTC (la última es la hora en curso; el frontend las pasa a hora local), con ceros en las
  que no hay datos. `cycles` son los 20 últimos ciclos con actividad, del más reciente al más antiguo.
  `kpis.db_size_mb` es `float` o `null` si no se pudo medir el fichero. Tras arrancar, mientras no
  haya ciclo en memoria y no pase `cycle_stale_min`, la luz `recogida` está en ámbar con detalle
  `Arrancando`; los ciclos antiguos de la base no la ponen en rojo.

## Escritura
- `POST /api/v1/events` cuerpo `{"events": [{"article_id": int, "type": "impression"|"open"|"return"|"expand", "ms": int, "ts": str}]}`
  (hasta 500 por petición) → `{"accepted": int}`. Requiere sesión; los eventos se guardan para esa cuenta.
  El cuerpo debe ser `Content-Type: application/json` (415 si no), también desde `navigator.sendBeacon`.
- `GET /api/v1/sources` → `{"items": [Source]}`. No incluye las fuentes quitadas desde el panel.
  El administrador ve todas las no quitadas; las cuentas normales y quien no tiene sesión, solo las
  activas. Las fuentes van en orden alfabético real (sin tildes ni mayúsculas; el espacio cuenta).
  Con sesión, cada fuente lleva `in_feed`: `false` si esa cuenta la ha excluido de su portada.
  `origin` = `config` (viene de `config/sources.yaml`) o `panel` (añadida desde la web). Para el
  administrador, además, `proxy_mode` y `proxy_until` (fin de la ventana automática por proxy).
- `GET /api/v1/me/sources` → `{"excluded": [str], "order": {categoría: [str]}}`. `excluded`: ids de
  los medios que la cuenta ha apagado, sin repetir y en el orden alfabético de la columna. `order`:
  una lista por categoría, del preferido al menos preferido, con una clave por cada categoría que
  tenga alguna fuente no quitada (`general` primero y el resto alfabético). Cada lista lleva solo
  fuentes de esa categoría, sin repetir, sin ids desconocidos ni excluidos; vacía si la cuenta no ha
  elegido orden en esa categoría. Requiere sesión. El valor guardado antiguo (una lista única) se
  reparte por la categoría de cada fuente conservando el orden relativo.
- `PUT /api/v1/me/sources` cuerpo `{"excluded": [str], "order"?: {categoría: [str]}}` →
  `{"excluded": [str], "order": {categoría: [str]}}`. Requiere sesión. 400 si algún id de `excluded`
  no es una fuente no quitada o si se excluyen todas las que esa cuenta ve («Deja al menos un
  periódico»). `order` debe ser un objeto: una clave que no sea una categoría con fuentes no quitadas
  da 400 `La categoría '<x>' no existe`; un id que no sea fuente da 400 `La fuente '<id>' no existe`
  y uno de otra categoría, 400 `La fuente '<id>' no es de la categoría '<categoría>'`. Se quitan los
  repetidos (queda la primera aparición) y los ids que estén en `excluded`. Una categoría ausente del
  objeto conserva su lista guardada filtrada contra el nuevo `excluded`. Si el cuerpo no trae `order`,
  se conserva todo lo guardado, filtrado contra el nuevo `excluded`. El orden de cada categoría decide
  qué artículo encabeza las historias de esa categoría en portada, deportes, Para mí, las vistas
  propias y el detalle; los medios excluidos salen de la portada, las vistas, Opinión y la búsqueda de
  esa cuenta y se siguen pudiendo abrir desde la columna de periódicos.
- `POST /api/v1/sources/discover` cuerpo `{"url": str}` → `Discovery`. No guarda nada: deduce el
  nombre, un id libre, los RSS y si hace falta leer la portada sin IA. 400 con el mensaje si la
  dirección no se puede abrir o no tiene ni RSS ni titulares legibles. Si la descarga directa falla
  por bloqueo o red y hay proxy activo, se repite por el proxy y la respuesta lleva
  `"needs_proxy": true`. Solo administrador.
- `POST /api/v1/sources` cuerpo `{"id": str, "name": str, "category": "general"|"deportes",
  "home_url": str, "rss_urls": [str], "wp_json_urls"?: [str], "scrape_home": bool,
  "proxy_mode"?: "direct"|"auto"|"always"}`
  → 201 `Source` con `origin: "panel"` y `enabled: true`; `proxy_mode` por defecto `auto`. Valida id
  (`[a-z0-9_]+`), nombre no vacío, categoría, `home_url`, `rss_urls` y `wp_json_urls` http(s) y que
  haya al menos un RSS, un feed JSON de WordPress o `scrape_home`. 409 si el id ya existe sin quitar.
  Se recoge en el siguiente ciclo.
- `PATCH /api/v1/sources/<id>` cuerpo `{"enabled"?: bool, "cadence_min"?: int|null, "name"?: str,
  "category"?: "general"|"deportes", "proxy_mode"?: "direct"|"auto"|"always", "ideology"?: str|null}`
  (`null` o 0 = cadencia global; `ideology` `null` = sin asignar) → `Source`. 404. 400 si `cadence_min`
  está fuera de 5..1440, el nombre está vacío, la categoría no es válida, `proxy_mode` no es uno de los
  tres valores o `ideology` no es una línea válida. Solo administrador.
- `DELETE /api/v1/sources/<id>` → 204. Marca la fuente como quitada: sale de la lista, deja de
  recogerse y sus artículos e historial se conservan. 404 si no existe o ya estaba quitada. Solo
  administrador.
- `GET /api/v1/settings` → `{"cadence_min", "profile_text", "weights": {"interest","editorial","freshness"}, "retention_days", "digest_hour", "feed_window_hours", "opinion_window_hours", "opinion_per_source_max", "author_fetch_max", "generic_image_min_articles", "alerts_email", "x_post_digest", "x_post_weekly", "headline_min_sources", "headline_min_interval_min", "headline_regen_growth", "headline_max_per_cycle", "headline_batch_size", "headline_max_words"}`.
  Devuelve los globales con las claves de usuario de la cuenta encima. Requiere sesión.
  `retention_days` solo caduca los vectores de IA de los artículos: las portadas, historias y
  recogidas no se borran. Las horas y el límite de las fotos de portada no se exponen aquí.
- `PATCH /api/v1/settings` cuerpo parcial con esas claves → ajustes resultantes. 400 si inválido (no
  guarda nada); `profile_text` no puede pasar de 2000 caracteres. Claves de usuario (`profile_text`,
  `weights`) se guardan para esa cuenta. Claves de
   administrador (`cadence_min`, `feed_window_hours`, `opinion_window_hours`, `opinion_per_source_max`,
   `retention_days`, `digest_hour`, `author_fetch_max`, `generic_image_min_articles`, `alerts_email`,
   `x_post_digest` y `x_post_weekly` (booleanos), `headline_min_sources` 1..100, `headline_min_interval_min` 0..1440, `headline_regen_growth` >= 0,
   `headline_max_per_cycle` 1..1000, `headline_batch_size` 1..100, `headline_max_words` 1..100,
   `public_api_rate_per_hour` 1..100000)
   son globales y sin ser administrador → 403 sin guardar nada. `alerts_email` (por defecto `true`)
   activa los avisos por correo cuando un medio o el proxy cambia a `error` o vuelve a `ok`.
- `POST /api/v1/views` cuerpo `{"name": str, "description": str}` → `View` (201). Requiere sesión.
  400 nombre vacío o repetido en la cuenta, nombre de más de 80 caracteres, descripción de más de
  500 o más de 20 vistas en la cuenta; 503 sin IA. Tarda unos segundos (calcula el embedding y
  decide los artículos de los últimos 2 días).
- `DELETE /api/v1/views/<key>` (`v<id>`) → 204. 404 si no existe o es de otra cuenta. 400 si es fija.
- `POST /api/v1/cycle` → `{"ok": true}` (lanza un ciclo forzado en segundo plano; vuelve al instante). Solo administrador.

## Consumo de IA
Días y meses en hora de Madrid (`Europe/Madrid`). `Bucket = {"key": str, "usd": float, "calls": int,
"prompt_tokens": int, "completion_tokens": int}` (`usd` = suma de `allowance_usd`). Solo administrador.
```
GET /api/v1/ai/usage → {
  "generated_at": str,
  "week":  [Bucket],   // 7 elementos: hoy y los 6 días anteriores, key "AAAA-MM-DD", del más antiguo al más reciente
  "month": [Bucket],   // un elemento por día del mes en curso (1..último), key "AAAA-MM-DD"; días futuros a cero
  "year":  [Bucket],   // 12 elementos: mes en curso y los 11 anteriores, key "AAAA-MM"
  "by_kind_today": [Bucket],  // día en curso por tipo de llamada (key = kind), de mayor a menor usd
  "by_kind":  [Bucket],  // mes en curso por tipo de llamada (key = kind), de mayor a menor usd
  "by_model": [Bucket],  // mes en curso por modelo (key = model), de mayor a menor usd
  "by_provider": [Bucket],  // mes en curso por proveedor (key = provider), de mayor a menor usd
  "month_kinds_by_day": [   // un elemento por día del mes en curso
    {"day": "AAAA-MM-DD", "by_kind": {kind: {"calls": int, "prompt_tokens": int,
                                             "completion_tokens": int, "usd": float}}}
  ],
  "projection": {
    "month": "AAAA-MM", "spent_usd": float,
    "since": str|null,
    "elapsed_days": float,
    "remaining_days": float,
    "remaining_usd": float,
    "projected_total_usd": float
  }
}
```
Sin uso en el mes (o `elapsed_days` < 1 hora): `since` según la regla, `remaining_usd` 0 y `projected_total_usd` = `spent_usd`.

Cada llamada se registra con el `kind` de su función: `tag` (etiquetado), `embed` (vectores de artículos),
`cluster` (agrupado), `merge` (fusión de duplicados), `titulares` (titulares generados), `view_match`
(emparejamiento de vistas), `view_embed` (creación de vistas), `profile` (perfil de interés), `digest`
(resumen diario), `redaccion` (redacción propia) y `redaccion_verificacion` (verificación de redacción).
`view` es el histórico combinado anterior a la separación de vistas.

## Motor de IA
Selección de proveedor y modelo y gestión de claves. Todo solo administrador. La API nunca devuelve
una clave: solo si está configurada, su origen y sus últimos 4 caracteres. Proveedores, en este orden:
`opencode_go` «OpenCode Go», `anthropic` «Anthropic», `deepseek` «DeepSeek», `openrouter` «OpenRouter».
Solo OpenCode Go y OpenRouter ofrecen embeddings. Proveedor desconocido en la ruta → 404.
```
ProviderKey = {"configured": bool, "source": "web"|"env"|null, "hint": str|null}
Provider = {"id": str, "label": str, "chat": true, "embeddings": bool, "key": ProviderKey}
ModelInfo = {"id": str, "name": str, "input_usd_m": float|null, "output_usd_m": float|null,
             "context": int|null}
```
- `GET /api/v1/ai/config` → `{
    "chat": {"provider": str, "model": str},
    "embed": {"provider": str, "model": str},
    "monthly_budget_usd": float|null,
    "ready": bool, "problem": str|null, "disabled": bool,
    "providers": [Provider] }`. `providers` va en el orden fijo de arriba. `ready` es falso si falta
  la clave del chat o de los embeddings, si el gasto registrado del mes alcanza
  `monthly_budget_usd` («Presupuesto del mes agotado (x $ de y $)») o si las claves guardadas no
  se pueden descifrar; `problem` dice el motivo. `disabled` refleja `LAREDACCION_AI_DISABLED=1`.
- `PUT /api/v1/ai/keys/<provider>` cuerpo `{"api_key": str}` → `Provider`. Valida la clave pidiendo la
  lista de modelos del proveedor; si falla → 400 con el motivo. Clave vacía → 400 «Pega la clave».
  La clave guardada en la web manda sobre la del entorno.
- `DELETE /api/v1/ai/keys/<provider>` → 204. Borra la clave de la web; si había una de entorno, vuelve
  a usarse. 404 si no había clave guardada en la web.
- `GET /api/v1/ai/providers/<provider>/models` → `{"items": [ModelInfo]}`, con la clave efectiva y
  ordenados por nombre. 400 «Falta la clave de X» o el error del proveedor.
- `PUT /api/v1/ai/config` cuerpo `{"chat_provider": str, "chat_model": str, "embed_provider": str,
  "monthly_budget_usd": float|null}` → lo mismo que `GET /ai/config`. Valida que los proveedores sean
  conocidos, que `embed_provider` sea `opencode_go` u `openrouter`, que ambos tengan clave, que
  `chat_model` esté en la lista en vivo del proveedor (si no, 400 «El modelo X no está en la lista de Y»)
  y que el presupuesto sea mayor que 0 o null. El cambio surte efecto en la siguiente llamada, sin
  reiniciar.

## Cuenta de IA
Medidores de los proveedores que se están usando (el del chat y, si es otro, el de embeddings). Solo
administrador. Siempre 200; los fallos van en el `error` de cada proveedor.
```
GET /api/v1/ai/account → {
  "providers": [{
    "provider": "opencode_go"|"anthropic"|"deepseek"|"openrouter",
    "label": str,
    "checked_at": str,
    "windows": [{"key": str, "label": str, "status": "ok"|"warn"|"limit", "percent": float,
                 "resets_at": str|null}],
    "figures": [{"label": str, "value": str}],
    "error": str|null
  }]
}
```
`windows` trae las ventanas propias de cada proveedor (OpenCode Go: «5 horas», «Semana», «Mes»;
OpenRouter: «Saldo» y «Límite de la clave») y añade «Presupuesto del mes» si hay presupuesto.
`figures` trae cifras ya formateadas en castellano (saldo, gastos y «Gasto registrado este mes»).
Anthropic y DeepSeek no publican ventanas; Anthropic solo avisa de que su gasto se calcula con la
tabla de precios. `status`: `ok` < 80 %, `warn` 80–99 %, `limit` ≥ 100 %. Caché de 60 s por proveedor.
Sin clave, ese proveedor viene con `windows` y `figures` vacíos y `error` «Falta la clave de X».

## Resumen semanal
Cada `weekly_digest_weekday` (6 = domingo) a partir de `weekly_digest_hour` (9), hora de Madrid, se
guarda una foto fija con las `weekly_digest_size` (10) historias de los 7 días anteriores con más
medios distintos (desempate: más artículos, luego la más antigua). Sin IA: usa el titular generado si
existe. Si el servidor estaba parado a esa hora, se genera al volver con la semana que acababa
entonces; sin historias de 2 o más medios no se guarda.
```
WeeklyItem = {"story_id": int, "title": str, "generated": bool, "n_sources": int,
              "articles": [{"source_id": str, "source_name": str, "title": str, "url": str}]}
```
- `GET /api/v1/weekly` → `{"items": [{"day": "YYYY-MM-DD", "created_at": str}]}`, más reciente primero.
- `GET /api/v1/weekly/latest` y `GET /api/v1/weekly/<day>` → `{"day", "created_at", "items":
  [WeeklyItem]}`. 404 si no existe; 400 si `day` no es una fecha. Públicas.

## Bot de X (solo administrador)
Desactivado mientras falte alguna de las cuatro credenciales; la cola se llena igual. Cada ciclo
publica las pendientes más antiguas hasta el límite diario (envíos del día de Madrid) con
`POST https://api.x.com/2/tweets` firmado con OAuth 1.0a. 201 → `sent`; 429, 5xx o error de red →
sigue `pending` (a los 3 intentos, `failed`); otro 4xx → `failed`. La API de X puede tener coste
según el plan de la cuenta.
```
XQueueItem = {"id": int, "text": str, "url": str|null, "origin": str, "created_at": str,
              "status": "pending"|"sent"|"failed"|"discarded", "attempts": int,
              "sent_at": str|null, "error": str|null, "tweet_id": str|null}
```
- `GET /api/v1/x` → `{"active": bool, "has_credentials": bool, "hints": {campo: últimos 4|null},
  "daily_limit": int, "sent_today": int, "reports": {"daily": bool, "weekly": bool},
  "queue": [XQueueItem]}` (últimas 50).
- `PUT /api/v1/x` cuerpo `{"api_key"?, "api_secret"?, "access_token"?, "access_secret"?,
  "daily_limit"?: int}`; vacío u omitido = conservar el valor guardado → como `GET`. 400 si el
  límite no es válido. Los secretos se guardan cifrados y nunca se devuelven.
- `DELETE /api/v1/x` → 204: borra las credenciales (bot desactivado); la cola se conserva.
- `DELETE /api/v1/x/queue/<id>` → 204: descarta una pendiente. 404 si no existe; 409 si no está
  pendiente.
- Para encolar desde el código: `xbot.enqueue(conn, text, url, origin, now)`; texto + URL (que cuenta
  23) en 280 caracteres como máximo.
