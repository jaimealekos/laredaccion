# API de La Redacción — v1

Contrato entre backend y frontend. Todo JSON UTF-8. Prefijo `/api/v1`. Fechas ISO 8601 con zona
(`2026-11-26T10:00:00+00:00`). Errores: `{"error": "<mensaje en castellano>"}` con 400 (petición
inválida), 401 (hace falta sesión), 403 (hace falta administrador), 404 (no existe), 413 (cuerpo de
la petición mayor que `max_body_bytes`, 1 MiB por defecto), 429 (demasiados intentos, límite diario
de vistas nuevas, exceso de solicitudes pendientes o sin hueco para calcular contraseña) y 503 (IA
desactivada o caída cuando la operación la necesita; sin detalle interno del proveedor).

## Páginas HTML

- `GET /` → `index.html` con la tarjeta general de La Redacción y sus meta etiquetas para redes.
- `GET /historia/<id>` → `index.html` con la tarjeta de la noticia (titular, entradilla y foto; sin
  foto, la imagen de la casa). `id` es un entero de 1 a 2**63-1; si no existe, 404 con la misma
  página y la tarjeta general. Siempre se atiende como visitante anónimo y no escribe en la base.
  Ambas páginas salen como `text/html; charset=utf-8`, con `Cache-Control: no-cache` y las
  cabeceras de seguridad de siempre; `index.html` se lee del disco en cada petición y los enlaces
  relativos se sirven absolutos (sin `<base>`, que la CSP prohíbe).

## Sesión

Cookie `lr_session` (HttpOnly, SameSite=Lax, Path=/, 30 días; `Secure` si la petición llegó por
HTTPS o `LAREDACCION_PUBLIC_URL` empieza por `https://`; en ese caso se llama
`__Host-lr_session`, y en HTTP local `lr_session`). El navegador la manda sola en peticiones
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
  "image_credit": str|null,       // autor o agencia de `image` según el pie del medio; null si no consta
  "ideology": str|null,           // línea ideológica del medio
  "title_changed": bool,
  "title_versions": [{"title": str, "seen_at": str}]  // solo si title_changed
}
Story = {
  "id": int, "title": str, "score": float, "first_seen": str, "updated_at": str,
  "n_sources": int, "sources": [{"id": str, "name": str}],
  "explanation": [{"label": str, "value": float}],
  "lead": Article,                 // artículo principal (menor posición en portada)
  "articles": [Article],           // en el feed, uno por medio (el primero); la ficha trae todos
  "photos": [{"url": str, "credit": str|null, "source_id": str, "source_name": str}],
                                   // ya ordenadas; feed y Archivo: máx. 6; ficha: todas
  "summary": str|null,             // entradilla completa de uno de los medios (nunca cortada a medias)
  "generated_title": {"text": str, "generated_at": str}|null,  // titular reescrito por IA
  "redaccion": {"headline": str, "standfirst": str, "paragraphs": [str],
                "sources": [{"source_id": str, "name": str}],  // periódicos usados
                "created_at": str, "updated_at": str}|null,    // redacción propia fusionando fuentes
  "cambio": {"tipo": "giro", "texto": str, "at": str} |
            {"tipo": "sube", "portadas": int, "antes": int, "at": str},  // solo si lo hay
  "cadence_min": int               // ciclo de recogida con el que se calculan las horas
}
// Si `redaccion` existe, su headline y standfirst son los visibles; title, summary y
// generated_title quedan como respaldo. En la ficha se muestra el cuerpo redactado
// y debajo se conservan los artículos y titulares de cada medio.
// "cambio" solo aparece si hay giro o subida: un giro es una redacción «lista» con
// novedad anotada hace menos de 12 h (gana sobre «sube»); una subida es una historia
// que pasa de al menos 5 portadas a 4 más que la medida anterior de hace 3 a 6 h y
// 1,6 veces aquella (la última medida debe ser de hace menos de 2 h).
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

`photos` trae las fotos servibles de todos los artículos de la historia, ya ordenadas según la prioridad
de fotos (ver «Prioridad de fotos»). Las direcciones repetidas cuentan como una sola foto: queda en el
puesto mejor de sus artículos y toma autor y medio del primer artículo con autor o, si ninguno lo tiene,
del primero. El feed y las instantáneas nuevas del Archivo devuelven como mucho 6 fotos; la ficha, todas.
Las instantáneas antiguas del Archivo pueden no traer `photos`.

## Autenticación

- `GET /api/v1/session` → `{"user": User|null, "ai_enabled": bool, "last_update": str|null}`. Pública.
  `last_update` = `finished` del último ciclo terminado.
- `POST /api/v1/auth/login` cuerpo `{"login": str, "password": str}` (`login` = usuario o correo, sin
  distinguir mayúsculas; `login` máximo 254 caracteres y `password` máximo 1024) → `{"user": User}` y
  pone la cookie. 401 `{"error": "Usuario o contraseña incorrectos"}` (mismo mensaje exista o no el
  usuario, o si aún no tiene contraseña). El bloqueo por cuenta y IP crece con los fallos: 5 fallos
  → 1 min, 10 → 15 min, 20 → 1 h (429 con `{"error": "Demasiados intentos; espera ..."}`); usuario y
  correo de una misma cuenta comparten contador y un fallo desde otra IP no bloquea al dueño.
  Además, una misma IP con 20 fallos en 15 min queda bloqueada 15 min. Un acierto pone a cero el
  contador de esa cuenta. Si todos los huecos de cálculo de contraseña (`password_hash_concurrency`,
  2 por defecto) están ocupados más de ~2 s → 429 «Demasiados intentos a la vez; prueba en unos
  segundos».
- `POST /api/v1/auth/logout` → 204, borra la sesión y la cookie. Sin sesión, también 204.
- `POST /api/v1/auth/password` cuerpo `{"current": str, "new": str}` (cada una máximo 1024) → 204.
  401 sin sesión; 400 «La contraseña actual no es correcta»; 400 si `new` tiene menos de 10
  caracteres; los fallos al comprobar la actual usan el mismo contador por cuenta e IP que el login
  (429 si está bloqueado o no hay hueco de hash). Las demás sesiones del usuario se cierran.
- `POST /api/v1/auth/invite/check` cuerpo `{"token": str}` → `{"username": str, "email": str}`; 404
  `{"error": "La invitación no existe o ha caducado"}`. El token no viaja en la URL: el frontend lo
  lee del fragmento `#/invitacion/<token>` y lo manda en el cuerpo.
- `POST /api/v1/auth/invite` cuerpo `{"token": str, "password": str}` (`password` máximo 1024) → `{"user": User}`: fija la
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

## Prioridad de fotos (solo administrador)

Lista única ordenada, de más a menos prioridad. Cada entrada de la respuesta es
`{"type": "source", "id": str, "name": str}` o `{"type": "tag", "text": str}`; al guardar, las de medio
solo llevan `{"type": "source", "id": str}`. Solo contiene lo que tiene prioridad: los medios que no
están quedan detrás en el orden automático. Sin nada guardado, la lista es `Associated Press`, `AP`,
`Reuters` y `AFP` (como etiquetas, en ese orden); una lista vacía guardada es vacía. Una etiqueta
coincide si aparece como palabra o frase completa en el autor de la foto (`image_credit`), sin distinguir
mayúsculas ni tildes: `AP` coincide con `AP Photo/X` y `X / AP`, no con `Capa`. El puesto de una foto es
el de la primera entrada que cumpla, sea su medio o una etiqueta; las que no cumplen ninguna van al
final en el orden de siempre. No cambia qué titular encabeza la historia ni el orden de los medios.

- `GET /api/v1/photo-priority` → `{"items": [entrada]}`; las de medio llevan `name`. Al leer se
  descartan los medios que se hayan quitado después.
- `PUT /api/v1/photo-priority` cuerpo `{"items": [entrada]}` → lo mismo que GET. Valida tipo conocido;
  medio existente y no quitado; etiqueta sin espacios sobrantes, de 2 a 60 caracteres y con alguna letra
  o número; máximo 50 etiquetas; repetidos fuera (vale la primera aparición; las etiquetas no distinguen
  mayúsculas ni tildes). Si no valida, 400 con mensaje y no guarda nada. Al guardar invalida la caché de
  lectura.

## Debates de opinión (solo administrador)

Temas de opinión agrupados y clasificados por IA, con correcciones manuales que mandan siempre.

- `GET /api/v1/opinion-topics` → `{"items": [{"id": int, "name": str, "question": str,
  "yes_label": str|null, "no_label": str|null, "hidden": bool, "debate": bool,
  "columns": [{"id": int, "title": str, "author": str|null, "source_name": str, "url": str,
               "stance": "yes"|"no"|"unclear"|null, "manual": bool}]}]}`: temas activos con pregunta.
- `PUT /api/v1/opinion-topics/<id>` cuerpo `{"hidden": bool}` → como GET; oculta o muestra la barra del
  tema. 404 si el tema no existe. Al guardar invalida la caché de lectura.
- `PUT /api/v1/opinion-topics/<id>/columns/<article_id>` cuerpo
  `{"stance": "yes"|"no"|"unclear", "question": <pregunta que se veía>}` → como GET; marca la postura como corrección manual (`manual:
  true`). 400 si la postura no es válida o la pregunta del tema ya es otra; 404 si el tema o la columna del tema no existen. Al guardar
  invalida la caché de lectura.

## Permisos

| Endpoint | Quién |
|---|---|
| `GET views, stories, stories/<id>, search, opinion, sources, sources/<id>/front, archive, archive/<id>, weekly, weekly/latest, weekly/<day>, digest/latest, digests, digests/<day>, session` | todos |
| `POST api-requests` | todos (3 por hora y IP) |
| `GET /api/public/v1/stories` y `GET /api/public/v1/rss` | con clave `X-API-Key` o `?key=` de un cliente aprobado (600 peticiones por hora) |
| `GET settings` (sin sesión: 401), `PATCH settings` (claves de usuario), `GET/PUT me/sources` | con sesión |
| `GET ai/usage`, `ai/account`, `ai/config`, `ai/providers/<provider>/models`; `PUT ai/config`; `PUT/DELETE ai/keys/<provider>`; `status`; `PATCH sources/<id>`; `POST sources/discover`, `POST sources`, `DELETE sources/<id>`; `PATCH settings` (claves de administrador); `POST cycle`; `users`; `GET/PUT/DELETE mail` y `POST mail/test`; `GET/PUT/DELETE proxy` y `POST proxy/test`; `GET/PUT photo-priority`; `GET opinion-topics`, `PUT opinion-topics/<id>` y `PUT opinion-topics/<id>/columns/<article_id>`; `api-clients` y `api-clients/<id>/approve|reject|revoke`; `GET/PUT/DELETE x` y `DELETE x/queue/<id>` | administrador |

Sin sesión, el feed usa los ajustes globales. `GET /views` devuelve `general`, `nacional`,
`internacional` y `deportes`, con y sin sesión.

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
  solicitud se guarda igual y solo queda en el log; el aviso se envía fuera de la petición y nombre y
  propósito van en una sola línea sin saltos. Máximo 3 solicitudes nuevas por IP y hora y como mucho
  `api_requests_pending_max` (20 por defecto) solicitudes pendientes en total; pasado → 429.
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
  historias más recientes de los últimos `public_rss_days` (30 por defecto) días y el mismo filtro `q`. Cada `item` lleva `title`, `link`, `guid`
  (`laredaccion-story-<id>`, `isPermaLink="false"`), `pubDate` y `description` con la entradilla
  redactada (si existe) y la lista de medios y enlaces (HTML escapado).

## Lectura
- `GET /api/v1/views` → `{"items": [View], "termometro": bool}`: `termometro` dice si hay al menos 4 medios
  de cada lado en el termómetro (calculado solo con los medios, sin montar el feed). `items`:
  `general` «Portada», `nacional` «Nacional»
  («La actualidad de España»), `internacional` «Internacional» («La actualidad del mundo») y
  `deportes` «Deportes».
  `nacional` = historias no deportivas ni internacionales, de medios de categoría `general`, por nota.
  `internacional` = historias no deportivas con más de la mitad de sus artículos con ámbito
  `internacional`, por medios distintos con algún artículo en las últimas 24 h (×1,5 si al menos el
  25 % de esos artículos son de España o la mencionan) y, a igualdad, por nota.
  `deportes` = historias cuyo tema más frecuente es `deportes`, de cualquier medio y ordenadas como
  Portada.
- `GET /api/v1/stories?view=<key>&limit=<1..100, def 40>&offset=<def 0>` → `{"items": [Story], "view": View}`.
  404 si la vista no existe. Sin sesión
  solo se admite `limit=40` y `offset` múltiplo de 40; cualquier otro valor → 400. Si el `offset`
  llega al tope o lo supera (`>= 400` sin sesión, `>= 2000` con sesión) → 200 con `items` vacío,
  para que el frontend deje de pedir más páginas. Solo las
  historias del top de Portada (`offset + posición < redaccion.portada_top`, 80: Portada y Segunda portada; 40 con `redaccion_segunda` a `false`) llevan `redaccion`;
  las páginas siguientes (`offset=80` en adelante) usan el método viejo, sin `redaccion` ni
  llamadas a IA (titular generado o del medio, entradilla y resumen). Las historias
  y artículos de opinión (`kind=opinion`, URL `/opinion/` o sección «Opinión») no salen en ninguna
  vista del feed: van solo a `GET /opinion`. Tampoco salen los resultados automáticos de sorteos
  (Bonoloto, Primitiva, Euromillones, Lotería Nacional, Quiniela, Cupón de la ONCE…). El resumen
  semanal y la API pública aplican las mismas exclusiones; también se excluye la galería diaria
  «Portada del <día>» de un medio. La Portada general (`general`) excluye
  además las crónicas, directos, previas y resúmenes rutinarios de partidos y las ligas inferiores
  (siguen en `deportes`). En `general`, cada 5.ª posición de la página (5, 10… 40; 8 como mucho por
  página) es para la siguiente internacional seleccionada (al menos 3 medios en las últimas 24 h y
  tema más frecuente distinto de `gente`, `cultura`, `opinion` y `otros`), ordenadas por relevancia
  internacional; el resto de posiciones son no internacionales (nacional y deportes) por nota. Si la
  selección se agota siguen las no internacionales; agotadas estas, el resto de la selección y al
  final las internacionales no seleccionadas por su relevancia. Después, el baloncesto con menos de
  10 medios va al final de su página de 40; con 10 o más compite por nota. Los titulares no usan lugares vagos («la región», «la
  provincia»…).
- `GET /api/v1/stories/<id>` → `Story` (comparativa de titulares: `articles` trae los de todos los
  medios) más `"coverage": Coverage`: medios presentes y ausentes por línea ideológica de la misma
  categoría que la historia (`deportes` si es deportiva, si no `general`). En el orden de las líneas,
  con «Sin asignar» al final; se omiten las líneas sin medios presentes ni ausentes. 404.
- `GET /api/v1/search?q=<texto>&limit=<1..200, def 50>` → `{"items": [Article]}`. `q` vacío o sin
  ningún término válido → `{"items": []}`; si la consulta traía texto pero todos sus términos se
  ignoraron, añade `"ignored_terms": true`. Se ignoran los términos de 1 o 2 letras en minúscula
  (las siglas en MAYÚSCULAS como `PP`, `UE` o `IA` sí cuentan) y una lista corta de palabras vacías
  frecuentes (`que`, `del`, `los`, `las`, `una`, `por`, `con`, `para`…). Máximo 30 búsquedas por IP
  y minuto; pasado → 429. Con sesión, no devuelve artículos de los medios que la cuenta ha excluido.
- `GET /api/v1/opinion?limit=<1..100, def 40>` → `{"items": [Article + "score": float], "page": Page}`:
  `items` son los artículos de opinión de los últimos `opinion_window_hours`, los de mejor nota primero
  y como máximo `opinion_per_source_max` por medio. `position` es la mejor posición del artículo en la
  portada de su medio dentro de la ventana; `null` si solo apareció en el RSS. 400 si `limit` está
  fuera de rango. Con sesión, no incluye los medios que la cuenta ha excluido.
  `page` es la página de Opinión (se recalcula en cada lectura con la ventana y sin los medios
  excluidos; si no hay temas todavía, `topics` es `[]` y el resto va relleno):
```
Page = {
  "updated_at": str|null, "n_columns": int, "n_sources": int,
  "topics": [{"id": int, "name": str, "question": str|null,
              "debate": bool, "yes_label": str|null, "no_label": str|null,
              "n_columns": int, "n_sources": int,
              "columns": [Column + {"stance": "yes"|"no"|"unclear"|null}]}],
  "cartoons": [Column + {"full_image": str}], "loose": [Column]
}
Column = {"id": int, "title": str, "author": str|null, "source_id": str,
          "source_name": str, "summary": str|null, "image": str|null, "url": str,
          "first_seen": str}
```
  `question` solo va si `debate`; `stance` es `null` sin barra. La barra solo sale si el tema tiene
  ≥ 8 columnas de ≥ 5 medios, pregunta de sí o no y, tras validar citas literales, ≥ 2 «yes» y ≥ 2 «no»
  de ≥ 2 medios distintos cada lado, con yes+no ≥ 40 % de las columnas. Los temas con < 3 columnas o
  < 2 medios no salen (sus columnas pasan a `loose`). Los temas van por más medios y luego más columnas;
  las columnas por vueltas (una de cada medio por vuelta) y dentro de cada vuelta por colocación en
  `cartoons`: con imagen servible, máx. 12 y 2 por dibujante, más reciente primero.
  Los editoriales no van en `page`: tienen su propia sección y su propio endpoint.
  `loose`: hasta 24, 2 por medio, en el orden de `build_opinion`, sin repetir lo que ya sale arriba,
  sin editoriales ni lo marcado como noticia. Las firmas inservibles (vacías, iguales al medio, con `@`, dominios,
  «Autor Genérico», «Redacción…» o «Editorial…») salen como `null`; se quita el « .» final.
- `GET /api/v1/mirada` → `{"poco_contadas": [Story], "termometro": {...}}`. Público, sin argumentos,
  con la caché de lectura como Opinión. `poco_contadas`: hasta 4 historias fuera de las 40 primeras de
  la Portada, con relevancia ≥ 7, `first_seen` de las últimas 24 h, como mucho 2 medios y no
  deportivas, que según la IA cuenten un hecho nuevo con fuente (`facts.py`), ordenadas por relevancia
  y luego por `updated_at`. `termometro`:
  `{"disponible": bool, "izquierda": [{"story": Story, "bloques": {...}}], "derecha": [...]}`;
  `disponible` exige al menos 4 medios activos de categoría general con línea y puesto en portada en
  izquierda (izquierda + centroizquierda) y 4 en derecha (centroderecha + derecha); si no, listas
  vacías. Lista izquierda: hasta 6 asuntos de las 500 primeras de la Portada no deportivos con ≥ 3
  medios que los llevan en su última portada y cuota izquierda − cuota derecha ≥ 0,25, de mayor a
  menor; derecha: ≤ −0,25, de menor a mayor. `bloques` trae `llevan` y `total` de izquierda, centro y
  derecha.
- `GET /api/v1/editorial?limit=<1..200, def 100>&offset=<0..>` → `{"items": [Editorial], "total": int}`:
  todos los editoriales identificados en los artículos descargados de los medios activos (sin ventana
  temporal, sin tope por medio ni máximo de 10). La fecha de cada editorial es la menor de `first_seen`
  y `published_at` (o `first_seen` si no hay `published_at`); se ordena por ella y luego por `id`, de
  más reciente a más antiguo. Del mismo medio y mismo titular (sin mayúsculas ni espacios de los
  extremos) con menos de 24 h entre sus fechas solo sale el de `id` más bajo, también en `total`.
  `total` es el total antes de `limit`/`offset`. 400 si `limit` u `offset` están fuera de rango.
  Público; con sesión, no incluye los medios que la cuenta ha excluido.
  `Editorial = {"id": int, "title": str, "source_id": str, "source_name": str, "url": str, "first_seen": str, "date": str}`;
  `date` es la fecha del editorial en ISO 8601 UTC y `first_seen` se conserva.
- `GET /api/v1/videos` → `{"competitions": [{"id": str, "name": str}]}`: competiciones de vídeo
  configuradas, en orden de configuración. Público.
- `GET /api/v1/videos/<competición>` →
  `{"id": "laliga", "name": "La Liga", "season": "2026-27", "current_round": 17,
  "round_names": {"9": "Repesca"}, "embed_label": "DAZN"|null, "link_label": "LALIGA"|null,
  "teams": [{"id": "93", "name": "Athletic", "logo": "https://…"|null,
  "featured": bool}],
  "standings": [{"rank": 1, "team_id": "83", "team": "Barcelona", "logo": "…",
  "played": 18, "wins": 17, "draws": 0, "losses": 1, "goals_for": 71,
  "goals_against": 18, "diff": 53, "points": 51, "note": "Champions League"}],
  "matches": [{"id": "748…", "round": 17, "kickoff": "2026-12-21T20:00:00+00:00",
  "time_valid": true, "state": "post", "status": "STATUS_FULL_TIME",
  "home_id": "93", "away_id": "244", "home_score": 2, "away_score": 1,
  "goals": [{"minute": "73'", "player": "N. Tenaglia", "side": "home"|"away",
  "penalty": bool, "own": bool}],
  "embed_id": "UguBsuIBthE"|null, "link_id": "4Xh2J4SzQk8"|null,
  "news": [{"source_name": str, "title": str, "url": str}]}]}`.
  404 `{"error": …}` si la competición no existe. Solo la temporada en curso (la más reciente con
  partidos). `matches` por `round` (los sin jornada al final), `kickoff` e `id`; `teams` por nombre.
  `current_round` es la jornada del partido `post` o `in` más reciente cuya jornada tenga al menos
  la mitad de sus partidos jugados o en juego; si no hay, la menor con partidos; sin jornadas, null.
  `round_names` da nombre a las eliminatorias (vacío en La Liga); `featured`, equipos que van primero.
  Público, con caché por competición como Opinión y sin depender de la cuenta (`scope=None`).
  CSP: `frame-src https://www.youtube-nocookie.com`.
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
- `GET /api/v1/ai/usage` → ver «Consumo de IA».
- `GET /api/v1/ai/account` → ver «Cuenta de IA».
- `GET /api/v1/digest/latest` → `{"day": "2026-11-26", "text": "<markdown>", "created_at": str,
  "detail": [{"title": str|null, "items": [{"text": str, "story_id": int|null, "articles":
  [{"source_name", "title", "summary", "url"}]}]}] | null}` o 404. `story_id` es el id de la
  primera historia citada de la viñeta, o null si no cita ninguna válida; falta en los resúmenes
  antiguos. `detail` es null en los resúmenes antiguos.
- `GET /api/v1/digests` → `{"items": [{"day": "YYYY-MM-DD", "created_at": str}]}`, más reciente primero.
- `GET /api/v1/digests/<day>` → mismo objeto que `GET /digest/latest`; 404 si no hay resumen ese día;
  400 si `day` no es una fecha `YYYY-MM-DD`.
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
  El cuerpo debe ser `Content-Type: application/json` (415 si no), también desde `navigator.sendBeacon`.
  Cualquier petición con cuerpo mayor que `max_body_bytes` (1 MiB por defecto) → 413, por
  `Content-Length` o al leer un cuerpo sin esa cabecera.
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
  qué artículo encabeza las historias de esa categoría en portada, deportes y el detalle; los medios excluidos salen de la portada, Deportes, Opinión y la búsqueda de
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
- `GET /api/v1/ideology-proposal` (solo administrador) → `{"items": [{"id", "name", "ideology",
  "ideology_label"}]}`: medios activos sin línea que aparezcan en `config/lineas-propuestas.yaml`
  (`lineas: {id: línea}`; una línea desconocida da `ConfigError`).
- `POST /api/v1/ideology-proposal` (solo administrador) → `{"updated": int}`: guarda las líneas
  propuestas solo en los medios activos que aún no tienen línea, sin pisar las ya puestas; invalida
  la caché.
- `GET /api/v1/criteria` (solo administrador, sin caché) → `{"pairs": [{"a": {"id", "title",
  "standfirst"}, "b": {...}}], "votes": int, "decisive": int, "needed": 30, "weight": float,
  "default_weight": 0.15, "suggestion": {...}|null}`. Las parejas son informativas (su peso de
  empate depende de la atención y la relevancia), sin repetir parejas votadas y con cada historia
  como mucho 2 veces; titular y entradilla salen de la redacción propia si existe, si no del titular
  generado o el de la historia y su resumen, sin nota ni número de medios.
- `POST /api/v1/criteria/votes` cuerpo `{"a": int, "b": int, "choice": "a"|"b"|"igual"}` →
  `{"votes": int, "decisive": int, "suggestion": {...}|null}`. Guarda las medidas de ese momento;
  404 si alguna historia no existe, 400 si son la misma o la elección no es válida.
- `PUT /api/v1/criteria/weight` cuerpo `{"weight": float|null}` (0 a 0,5; `null` vuelve al de por
  defecto 0,15) → `{"weight": float}`. Invalida la caché.
  `suggestion` = `{"weight", "agreement_now", "agreement_suggested"}`: con al menos 30 votos
  decisivos (no «igual»), ajusta por máxima verosimilitud logística el peso de la trascendencia y lo
  acerca a 0,15; si no, es `null`.
- `GET /api/v1/settings` → `{"cadence_min", "weights": {"editorial","freshness"}, "retention_days", "digest_hour", "feed_window_hours", "opinion_window_hours", "opinion_per_source_max", "author_fetch_max", "generic_image_min_articles", "alerts_email", "x_post_digest", "x_post_weekly", "x_post_stories", "redaccion_segunda", "x_story_min_sources", "headline_min_sources", "headline_min_interval_min", "headline_regen_growth", "headline_max_per_cycle", "headline_batch_size", "headline_max_words"}`.
  Devuelve los globales con las claves de usuario de la cuenta encima. Requiere sesión.
  `retention_days` solo caduca los vectores de IA de los artículos: las portadas, historias y
  recogidas no se borran. Las horas y el límite de las fotos de portada no se exponen aquí.
- `PATCH /api/v1/settings` cuerpo parcial con esas claves → ajustes resultantes. 400 si inválido (no
  guarda nada). `weights` es clave de usuario y se guarda para esa cuenta. Claves de
   administrador (`cadence_min`, `feed_window_hours`, `opinion_window_hours`, `opinion_per_source_max`,
   `retention_days`, `digest_hour`, `author_fetch_max`, `generic_image_min_articles`, `alerts_email`,
   `x_post_digest`, `x_post_weekly`, `x_post_stories` y `redaccion_segunda` (booleanos), `x_story_min_sources` 1..100, `headline_min_sources` 1..100, `headline_min_interval_min` 0..1440, `headline_regen_growth` >= 0,
   `headline_max_per_cycle` 1..1000, `headline_batch_size` 1..100, `headline_max_words` 1..100,
   `public_api_rate_per_hour` 1..100000)
   son globales y sin ser administrador → 403 sin guardar nada. `alerts_email` (por defecto `true`)
   activa los avisos por correo cuando un medio o el proxy cambia a `error` o vuelve a `ok`.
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
`cluster` (agrupado), `merge` (fusión de duplicados), `titulares` (titulares generados), `digest`
(resumen diario), `redaccion` (redacción propia), `redaccion_verificacion` (verificación de redacción)
y `giro` (giro de la redacción).
`view`, `view_match`, `view_embed` y `profile` solo aparecen en el histórico: son de las vistas propias
y del perfil de interés, retirados el 22/12/2026.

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
  "daily_limit": int, "sent_today": int, "reports": {"daily": bool, "weekly": bool,
  "stories": bool}, "story_min_sources": int, "queue": [XQueueItem]}` (últimas 50, igual en los
  modos `api` y `twikit`).
- `PUT /api/v1/x` cuerpo `{"api_key"?, "api_secret"?, "access_token"?, "access_secret"?,
  "daily_limit"?: int}`; vacío u omitido = conservar el valor guardado → como `GET`. 400 si el
  límite no es válido. Los secretos se guardan cifrados y nunca se devuelven.
- `DELETE /api/v1/x` → 204: borra las credenciales (bot desactivado); la cola se conserva.
- `DELETE /api/v1/x/queue/<id>` → 204: descarta una pendiente. 404 si no existe; 409 si no está
  pendiente.
- Para encolar desde el código: `xbot.enqueue(conn, text, url, origin, now)`; texto + URL (que cuenta
  23) en 280 caracteres como máximo. Con `x_post_stories`, cada ciclo encola como mucho una noticia
  importante de Portada (`origin: "noticia"`) y la publica en la misma pasada; cada historia se tuitea
  una sola vez.
