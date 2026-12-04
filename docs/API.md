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
  "first_seen": str, "topic": str|null, "topic_label": str|null, "kind": str|null,
  "kind_label": str|null, "scope": str|null, "entities": [str], "position": int|null, "story_id": int|null,
  "author": str|null               // firma tal como la da el medio; null si no se conoce
}
Story = {
  "id": int, "title": str, "score": float, "first_seen": str, "updated_at": str,
  "n_sources": int, "sources": [{"id": str, "name": str}],
  "explanation": [{"label": str, "value": float}],
  "lead": Article,                 // artículo principal (menor posición en portada)
  "articles": [Article]            // todos, lead incluido, ordenados por posición
}
View = {"key": str, "name": str, "description": str, "builtin": bool}
Source = {"id": str, "name": str, "category": "general"|"deportes", "home_url": str,
          "rss_urls": [str], "scrape_home": bool, "origin": "config"|"panel",
          "enabled": bool, "cadence_min": int|null,
          "in_feed": bool}              // solo con sesión

Discovery = {"id": str, "name": str, "home_url": str, "rss_urls": [str],
             "scrape_home": bool, "home_items": int, "rss_items": int,
             "sample": [str], "notes": [str]}
```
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

## Permisos

| Endpoint | Quién |
|---|---|
| `GET views, stories, stories/<id>, search, opinion, sources, sources/<id>/front, archive, archive/<id>, digest/latest, digests, digests/<day>, session` | todos |
| `GET /stories?view=para-mi` o una vista `v<id>` | con sesión; la vista personalizada debe ser suya (si no, 404). Sin sesión, 401 |
| `POST events`, `GET interest`, `GET settings` (sin sesión: 401), `PATCH settings` (claves de usuario), `GET/PUT me/sources`, `POST views`, `DELETE views/<key>` (solo las suyas; ajena → 404) | con sesión |
| `GET ai/usage`, `ai/account`, `ai/config`, `ai/providers/<provider>/models`; `PUT ai/config`; `PUT/DELETE ai/keys/<provider>`; `status`; `PATCH sources/<id>`; `POST sources/discover`, `POST sources`, `DELETE sources/<id>`; `PATCH settings` (claves de administrador); `POST cycle`; `users`; `GET/PUT/DELETE mail` y `POST mail/test` | administrador |

Sin sesión, el feed usa los ajustes globales y ningún perfil de interés («perfil equilibrado»).
`GET /views` sin sesión devuelve solo `general` y `deportes`; con sesión, las tres fijas y sus vistas.

## Lectura
- `GET /api/v1/views` → `{"items": [View]}`: primero las fijas
  (`general` «Portada», `deportes` «Deportes», `para-mi` «Para mí»), después las personalizadas (`v<id>`).
  `deportes` = historias cuyo tema más frecuente es `deportes`, de cualquier medio y ordenadas como
  Portada (sin interés).
- `GET /api/v1/stories?view=<key>&limit=<1..100, def 40>&offset=<def 0>` → `{"items": [Story], "view": View}`.
  404 si la vista no existe o no es de la cuenta; 401 si la vista pide sesión y no la hay.
- `GET /api/v1/stories/<id>` → `Story` (comparativa de titulares: `articles` trae los de todos los medios). 404.
- `GET /api/v1/search?q=<texto>&limit=<1..200, def 50>` → `{"items": [Article]}`. `q` vacío → `{"items": []}`.
  Con sesión, no devuelve artículos de los medios que la cuenta ha excluido.
- `GET /api/v1/opinion?limit=<1..100, def 40>` → `{"items": [Article + "score": float]}`: artículos
  de opinión de los últimos `opinion_window_hours`, los de mejor nota primero y como máximo
  `opinion_per_source_max` por medio. `position` es la mejor posición del artículo en la portada de
  su medio dentro de la ventana; `null` si solo apareció en el RSS. 400 si `limit` está fuera de rango.
  Con sesión, no incluye los medios que la cuenta ha excluido.
- `GET /api/v1/sources/<id>/front` → `{"source": {"id", "name", "category", "home_url"},
  "fetched_at": str|null, "items": [Article + "heading_level": int|null]}`: la última recogida correcta
  de ese medio, en orden de portada (`position` ascendente, sin posición al final, después por `id`).
  Con `?at=<ISO con zona>`, la última recogida correcta con `ts <= at`; sin recogida hasta esa hora,
  `fetched_at` null e `items` vacío. `at` mal formado o sin zona → 400. Sin recogida correcta:
  `fetched_at` null e `items` vacío. 404 si el medio no existe.
- `GET /api/v1/archive` → `{"items": [{"id": int, "slot": str, "taken_at": str}]}`, más reciente
  primero. `slot` es la hora de la foto en ISO con zona de Madrid.
- `GET /api/v1/archive/<id>` → `{"id", "slot", "taken_at", "items": [Story]}`. 404 si no existe.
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

## Escritura
- `POST /api/v1/events` cuerpo `{"events": [{"article_id": int, "type": "impression"|"open"|"return"|"expand", "ms": int, "ts": str}]}`
  (hasta 500 por petición) → `{"accepted": int}`. Requiere sesión; los eventos se guardan para esa cuenta.
  El cuerpo debe ser `Content-Type: application/json` (415 si no), también desde `navigator.sendBeacon`.
- `GET /api/v1/sources` → `{"items": [Source]}`. No incluye las fuentes quitadas desde el panel.
  El administrador ve todas las no quitadas; las cuentas normales y quien no tiene sesión, solo las
  activas. Las fuentes van en orden alfabético real (sin tildes ni mayúsculas; el espacio cuenta).
  Con sesión, cada fuente lleva `in_feed`: `false` si esa cuenta la ha excluido de su portada.
  `origin` = `config` (viene de `config/sources.yaml`) o `panel` (añadida desde la web).
- `GET /api/v1/me/sources` → `{"excluded": [str]}`: ids de los medios que la cuenta ha apagado,
  sin repetir y en el orden alfabético de la columna. Requiere sesión.
- `PUT /api/v1/me/sources` cuerpo `{"excluded": [str]}` → `{"excluded": [str]}`. Requiere sesión.
  400 si algún id no es una fuente no quitada o si se excluyen todas las que esa cuenta ve
  («Deja al menos un periódico»). Los medios excluidos salen de la portada, las vistas, Opinión y
  la búsqueda de esa cuenta; se siguen pudiendo abrir desde la columna de periódicos.
- `POST /api/v1/sources/discover` cuerpo `{"url": str}` → `Discovery`. No guarda nada: deduce el
  nombre, un id libre, los RSS y si hace falta leer la portada sin IA. 400 con el mensaje si la
  dirección no se puede abrir o no tiene ni RSS ni titulares legibles. Solo administrador.
- `POST /api/v1/sources` cuerpo `{"id": str, "name": str, "category": "general"|"deportes",
  "home_url": str, "rss_urls": [str], "scrape_home": bool}` → 201 `Source` con `origin: "panel"` y
  `enabled: true`. Valida id (`[a-z0-9_]+`), nombre no vacío, categoría, `home_url` http(s) y que haya
  al menos un RSS o `scrape_home`. 409 si el id ya existe sin quitar. Se recoge en el siguiente ciclo.
- `PATCH /api/v1/sources/<id>` cuerpo `{"enabled"?: bool, "cadence_min"?: int|null, "name"?: str,
  "category"?: "general"|"deportes"}` (`null` o 0 = cadencia global) → `Source`. 404. 400 si
  `cadence_min` está fuera de 5..1440, el nombre está vacío o la categoría no es válida. Solo
  administrador.
- `DELETE /api/v1/sources/<id>` → 204. Marca la fuente como quitada: sale de la lista, deja de
  recogerse y sus artículos e historial se conservan. 404 si no existe o ya estaba quitada. Solo
  administrador.
- `GET /api/v1/settings` → `{"cadence_min", "profile_text", "weights": {"interest","editorial","freshness"}, "retention_days", "digest_hour", "feed_window_hours", "opinion_window_hours", "opinion_per_source_max", "author_fetch_max", "generic_image_min_articles"}`.
  Devuelve los globales con las claves de usuario de la cuenta encima. Requiere sesión.
  `retention_days` solo caduca los vectores de IA de los artículos: las portadas, historias y
  recogidas no se borran. Las horas y el límite de las fotos de portada no se exponen aquí.
- `PATCH /api/v1/settings` cuerpo parcial con esas claves → ajustes resultantes. 400 si inválido (no
  guarda nada); `profile_text` no puede pasar de 2000 caracteres. Claves de usuario (`profile_text`,
  `weights`) se guardan para esa cuenta. Claves de
  administrador (`cadence_min`, `feed_window_hours`, `opinion_window_hours`, `opinion_per_source_max`,
  `retention_days`, `digest_hour`, `author_fetch_max`, `generic_image_min_articles`) son globales y
  sin ser administrador → 403 sin guardar nada.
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
  "by_kind":  [Bucket],  // mes en curso por tipo de llamada (key = kind), de mayor a menor usd
  "by_model": [Bucket],  // mes en curso por modelo (key = model), de mayor a menor usd
  "by_provider": [Bucket],  // mes en curso por proveedor (key = provider), de mayor a menor usd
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
