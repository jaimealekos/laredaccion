<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/wordmark-dark.svg">
    <img alt="La Redacción" src="docs/assets/wordmark.svg" width="482">
  </picture>
</h1>

<p align="center">
  <a href="docs/CHANGELOG.md"><img alt="Versión" src="https://img.shields.io/github/v/release/jaimealekos/laredaccion?label=versi%C3%B3n"></a>
  <a href="LICENSE"><img alt="Licencia: MIT" src="https://img.shields.io/badge/licencia-MIT-green"></a>
  <img alt="Plataforma: Docker" src="https://img.shields.io/badge/plataforma-Docker-lightgrey">
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-47848f">
</p>

<p align="center"><strong><!-- SINOPSIS_PROGRAMA -->Todas las portadas de la prensa en una sola página<!-- /SINOPSIS_PROGRAMA --></strong></p>

<p align="center"><!-- DESARROLLO_PROGRAMA -->Lee las portadas de los periódicos elegidos<br>y junta en una sola noticia lo&nbsp;que&nbsp;todos&nbsp;cuentan<br><br>Una IA reescribe el titular con los hechos y sin reclamo;<br>al lado queda cómo lo titula&nbsp;cada&nbsp;medio<br><br>Ordena por importancia y resume el día y&nbsp;la&nbsp;semana<br><br>Se instala con&nbsp;Docker<!-- /DESARROLLO_PROGRAMA --></p>

<div align="justify">

La Redacción lee cada pocos minutos las
portadas de los periódicos que elijas y junta en una sola noticia lo que todos cuentan. La IA
reescribe cada titular a partir de los de todos los medios: quita el clickbait, deja los hechos y
te enseña también cómo lo titula cada medio. Ordena la portada según lo que te interesa. Es software
libre y se instala en tu propio equipo o servidor con Docker.

</div>

![Portada de La Redacción](docs/screenshots/01-front-page.png)

<div align="justify">

## Qué hace, paso a paso

1. **Recoge las portadas.** Cada 30 minutos (lo eliges tú) lee la portada y los RSS de cada
   periódico: titular, entradilla, imagen, autor y posición en la portada. Trae 43 medios españoles de
   serie, y puedes añadir cualquier otro escribiendo su dirección: el programa descubre solo cómo
   leerlo, sin programar nada.
2. **Entiende cada titular.** Un modelo de IA etiqueta cada titular nuevo (tema, tipo de pieza, ámbito y
   protagonistas) y calcula su huella semántica.
3. **Junta la misma noticia.** Cuando varios periódicos cuentan el mismo hecho, sus titulares se
   agrupan en una sola **historia**, aunque cada uno lo diga con palabras distintas. La agrupación
   evita mezclar temas distintos y fusiona los seguimientos del mismo caso.
4. **Redacta la noticia.** En las historias que salen en portada, la IA reúne el texto de varias
   fuentes y escribe un titular y una entradilla limpios y un cuerpo en pirámide invertida, siguiendo
   las reglas de Auténtico Estilete: solo datos presentes en las fuentes, sin clickbait, sin
   valoraciones añadidas y con las atribuciones y discrepancias claras. En el resto de historias se
   mantiene el titular reescrito a partir de los titulares de todos los medios.
5. **Mide la importancia.** Una historia que abre cinco portadas pesa más que una que solo da un
   medio en un rincón.
6. **Ordena por importancia.** Cuenta qué medios llevan la noticia en portada ahora mismo y en qué
   puesto, y lo combina con una nota de trascendencia que pone la IA. Los pesos los ajustas tú.
7. **Te resume el día y la semana.** Un resumen diario y otro semanal con lo más importante, escritos
   por la IA a partir de las historias mejor situadas. Los dos se pueden publicar en X.

Además:

- **Redacción propia, titular reescrito y ficha completa.** El titular y la entradilla de portada
  abren la historia; dentro está el cuerpo redactado y, debajo, todos los medios con su orden
  temporal, sus titulares originales y los enlaces.
- **Comparar titulares.** Ves cómo lo cuenta cada medio, uno al lado del otro, y qué medios lo dan y
  cuáles no.
- **Deportes** aparte, con su propia portada.
- **Opinión** aparte: temas con sus columnas (y una barra de posturas si hay dos bandos claros) y viñetas.
  **Editorial** reúne todos los editoriales identificados en las descargas de los periódicos. Los artículos de
  opinión no salen en la portada.
- **La Liga y la Champions**, dentro de Deportes: los resúmenes en vídeo por jornada y por equipo, con goles, clasificación y crónicas de la
  prensa. Sin IA: partidos de ESPN y vídeos de YouTube, que no se cargan hasta que los pulsas.
- **Búsqueda y archivo** de portadas.
- **La portada de cada periódico** tal como la tiene ahora mismo.
- **Icono propio e instalación como app web.** Se añade a la pantalla de inicio en iPhone/iPad o Android con su icono; en la portada, lo no leído lleva un filete rojo fino discontinuo y las noticias abiertas quedan en un gris sutil.
- **API pública y RSS** de solo lectura, con clave, filtrables por fecha y palabra.
- **Varias cuentas.** Cada persona tiene sus periódicos y sus pesos. El administrador
  invita a las demás por correo. Cada cuenta ordena sus periódicos por categoría; ese orden decide
  qué titular abre cada historia.
- **Bot de X opcional.** Publica en X lo que se encola y, si se activa, el resumen diario y el
  semanal. Funciona con twikit y un túnel SOCKS; twikit usa la API interna de X, incumple sus reglas
  de automatización y puede costar la suspensión de la cuenta: úsalo con una cuenta dedicada.

## Filosofía

**Una portada es una decisión.** Lo que un periódico pone arriba dice tanto como lo que cuenta. Al
juntar las portadas se ven esas decisiones: qué abre cada uno, qué deja en un rincón y qué ni
siquiera menciona.

**No hace falta un medio neutral.** Es mejor leer varios a la vez. La diferencia entre ellos ya es
información: el verbo que elige cada uno, a quién pone de sujeto, qué cifra destaca.

**La importancia la marca el conjunto.** Si muchas redacciones independientes llevan una noticia
arriba, es la noticia del día.

**La portada es la misma para todos los temas.** El orden sale del peso en las portadas y de la
frescura, no de lo que has leído antes. El programa no te sigue ni busca que pases más rato en él.

**La IA reescribe sin inventar.** Lee los titulares y, en las historias de portada, el texto de
varias fuentes, y escribe un titular, una entradilla y un cuerpo limpios, fácticos y sin clickbait;
no añade cifras ni nombres que no estén en los originales y comprueba por código que no aparezcan
cifras o citas inventadas. La portada no te manda a un periódico concreto: te cuenta el hecho y te
deja elegir dónde leerlo, con todos los medios y enlaces a un clic.

Corre en tu equipo, la fórmula está a la vista y nadie más sabe qué lees.

## Capturas

**Una historia:** cómo la titula cada periódico, por qué sale donde sale y con qué peso.

![Historia con los titulares de cada medio](docs/screenshots/02-story.png)

| | |
|---|---|
| ![Resumen del día](docs/screenshots/03-digest.png) | ![Opinión](docs/screenshots/04-opinion.png) |
| Resumen del día | Opinión, por medio |
| ![Periódicos](docs/screenshots/05-newspapers.png) | |
| Añadir un periódico solo con su dirección | |
| ![Motor de IA](docs/screenshots/06-ai-engine.png) | ![Consumo IA](docs/screenshots/07-ai-usage.png) |
| Elegir proveedor y modelo de IA | Consumo y saldo de la IA |
| ![Ajustes del usuario](docs/screenshots/08-settings.png) | |
| Ajustes de cada lector | |

## Instalación

Necesitas [Docker](https://docs.docker.com/get-docker/) y una clave de alguno de estos proveedores de
IA: [OpenCode Go](https://opencode.ai), [OpenRouter](https://openrouter.ai),
[DeepSeek](https://platform.deepseek.com) o [Anthropic](https://console.anthropic.com). Para los
embeddings hace falta OpenCode Go u OpenRouter.

1. Descarga el programa y prepara la configuración:
   ```sh
   git clone https://github.com/jaimealekos/laredaccion.git
   cd laredaccion/app
   cp deploy/env.example .env
   ```
2. Edita `.env`: pon el usuario y el correo del administrador.
3. Arranca:
   ```sh
   docker compose up -d
   ```
4. Busca en el registro el enlace para poner tu contraseña y ábrelo (con el correo configurado llega
   por correo y no sale en el registro):
   ```sh
   docker compose logs laredaccion | grep invitacion
   ```
5. Entra en http://localhost:8098 → **Ajustes → Administración → Motor de IA**, pega tu clave y elige
   el modelo. La primera recogida empieza sola.

Las órdenes de Docker se lanzan siempre desde `app/`. Para actualizar: `git pull && docker compose up -d --build`;
si vienes de la 0.3 o anterior, mira antes el [registro de cambios](docs/CHANGELOG.md). Los datos se guardan en el volumen de
Docker `laredaccion_datos` (o en la carpeta que pongas en `LAREDACCION_DATA_PATH`).

### Publicarlo en internet (HTTPS)

No abras el puerto 8098 a internet: pon delante un proxy con HTTPS. Por defecto el puerto solo
escucha en el propio equipo.

**Con Caddy (incluido).** Apunta tu dominio a la máquina, añade al `.env`
`LAREDACCION_DOMAIN=tu.dominio`, `LAREDACCION_PUBLIC_URL=https://tu.dominio` y
`LAREDACCION_TRUSTED_PROXIES=*`, y arranca con:
```sh
docker compose --profile https up -d
```
Caddy saca y renueva el certificado solo, y usa el intercambio de claves postcuántico
**X25519MLKEM768** (ver [Seguridad](#seguridad)).

**Con tu Nginx.** Usa un subdominio propio (no una subruta) y algo así:
```nginx
server {
    listen 443 ssl;
    http2 on;
    server_name redaccion.example.com;
    ssl_certificate     /etc/letsencrypt/live/redaccion.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/redaccion.example.com/privkey.pem;
    ssl_protocols TLSv1.3;
    ssl_ecdh_curve X25519MLKEM768:X25519:prime256v1;   # postcuántico con OpenSSL 3.5 o posterior
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;

    location / {
        proxy_pass http://127.0.0.1:8098;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```
Con Apache vale lo mismo: `ProxyPass` a `http://127.0.0.1:8098/` y HTTPS en Apache.

## Motor de IA

Se elige en **Administración → Motor de IA**, y el cambio vale desde la siguiente llamada:

- **Chat** (etiquetar, agrupar, resumir): OpenCode Go, Anthropic, DeepSeek u OpenRouter, con la lista
  de modelos y precios leída en el momento del propio proveedor.
- **Embeddings**: OpenCode Go u OpenRouter, siempre el mismo modelo (Qwen3 Embedding 8B), así que
  cambiar de uno a otro no obliga a recalcular nada.
- **Consumo IA** enseña el gasto por día, modelo y proveedor, la previsión del mes y los medidores de
  cada proveedor: las cuotas de OpenCode Go, el saldo de DeepSeek y de OpenRouter, y un presupuesto
  mensual opcional.

Las claves también pueden ir en el `.env` (`LAREDACCION_AI_KEY` para OpenCode Go,
`LAREDACCION_ANTHROPIC_KEY`, `LAREDACCION_DEEPSEEK_KEY`, `LAREDACCION_OPENROUTER_KEY`). La que se
guarda en la web manda.

## Seguridad

La versión pública pasó una auditoría de seguridad antes de publicarse. Lo principal:

- **Cifrado postcuántico en las conexiones.** La imagen usa Debian 13 con OpenSSL 3.5, que negocia
  **X25519MLKEM768** (intercambio de claves híbrido clásico + ML-KEM) con los proveedores de IA y los
  periódicos que lo admiten. Caddy 2.10 hace lo mismo con los navegadores. Así el tráfico grabado hoy
  no se podrá descifrar mañana con un ordenador cuántico.
- **Secretos cifrados en reposo.** Las claves de IA y la contraseña del correo se guardan con
  AES-256-GCM (resistente a ataques cuánticos con clave de 256 bits). La clave maestra va en
  `LAREDACCION_SECRET_KEY` o se crea en `secret.key` dentro de los datos, con permisos 0600.
- **Contraseñas con scrypt** (N=2^17), sesiones con tokens aleatorios de 256 bits guardados solo como
  hash, cookie `HttpOnly`, `SameSite=Lax` y `Secure` con HTTPS.
- **El servidor no se deja usar contra tu red.** Todo lo que se descarga de terceros pasa por un
  filtro que rechaza direcciones privadas, locales y de metadatos de nube, revisa cada redirección,
  fija la IP comprobada (contra DNS rebinding) y corta respuestas de más de 5 MiB.
- **Cabeceras estrictas** (CSP sin scripts de terceros, `frame-ancestors 'none'`, `nosniff`,
  `no-referrer`, HSTS con HTTPS), comprobación de origen contra CSRF y sin recursos externos: las
  fuentes van incluidas.
- **Límites de acceso** por cuenta y por IP, con bloqueos que crecen con los fallos; invitaciones de un
  solo uso que caducan a los 7 días.
- **Tope de gasto real:** si pones un presupuesto mensual de IA, al alcanzarlo la IA se para hasta el
  mes siguiente.
- **Contenedor mínimo:** usuario sin privilegios, sistema de ficheros de solo lectura, sin
  capacidades del núcleo y con el puerto solo en `127.0.0.1` por defecto.

Un fallo de seguridad se comunica con un aviso privado en la pestaña *Security* del repositorio,
en lugar de una incidencia pública.

## Desarrollo

El programa entero está en `app/`; las órdenes se lanzan desde ahí.

- `backend/`: Python 3.12, FastAPI y SQLite. Solo expone la API JSON de [`docs/API.md`](docs/API.md).
- `frontend/`: HTML, CSS y JavaScript sin compilación; solo habla con esa API.
- `config/`: periódicos de partida (`sources.yaml`) y valores por defecto (`settings.yaml`).
- Arquitectura: [`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md).

```sh
cd app/backend && python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
LAREDACCION_AI_DISABLED=1 .venv/bin/python -m laredaccion.main     # http://localhost:8098
.venv/bin/python -m pytest -q
cd .. && node --test frontend/tests/*.test.mjs
```

## Licencia

[MIT](LICENSE).

</div>
