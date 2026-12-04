# La Redacción

<div align="justify">

**Todas las portadas de la prensa en una sola página.** La Redacción lee cada pocos minutos las
portadas de los periódicos que elijas y junta en una sola noticia lo que todos cuentan. Te enseña
cómo lo titula cada medio y ordena la portada según lo que te interesa. Es software libre y se
instala en tu propio equipo o servidor con Docker.

</div>

![Portada de La Redacción](docs/capturas/portada.png)

<div align="justify">

## Qué hace, paso a paso

1. **Recoge las portadas.** Cada 30 minutos (lo eliges tú) lee la portada y los RSS de cada
   periódico: titular, entradilla, imagen, autor y posición en la portada. Trae 21 medios españoles de
   serie, y puedes añadir cualquier otro escribiendo su dirección: el programa descubre solo cómo
   leerlo, sin programar nada.
2. **Entiende cada titular.** Un modelo de IA etiqueta cada titular nuevo (tema, tipo de pieza, ámbito y
   protagonistas) y calcula su huella semántica.
3. **Junta la misma noticia.** Cuando varios periódicos cuentan el mismo hecho, sus titulares se
   agrupan en una sola **historia**, aunque cada uno lo diga con palabras distintas.
4. **Mide la importancia.** Una historia que abre cinco portadas pesa más que una que solo da un
   medio en un rincón.
5. **Aprende lo que te interesa sin preguntarte.** Se fija en qué miras, qué abres y cuánto tiempo
   lees. No hay botones de «me gusta».
6. **Ordena y lo explica.** Cada historia dice por qué está donde está: interés, peso en las portadas
   y frescura. Los pesos los ajustas tú.
7. **Te resume el día.** Un resumen diario con lo más importante, escrito por la IA a partir de las
   historias mejor situadas.

**El resultado:** una sola portada con lo que importa hoy, sin repeticiones y en tu orden. Además:

- **Comparar titulares.** Abres una historia y ves cómo la cuenta cada medio, uno al lado del otro.
- **Vistas a tu medida.** Escribe «Vivienda y alquiler en Madrid» y tienes una sección que se llena
  sola. Además vienen «Portada», «Para mí» y «Deportes».
- **Opinión** aparte, con las columnas de cada medio.
- **Búsqueda y archivo** de todo lo recogido (30 días por defecto).
- **La portada de cada periódico** tal como la tiene ahora mismo.
- **Varias cuentas.** Cada persona tiene su perfil, sus vistas y sus periódicos. El administrador
  invita a las demás por correo.

## Por qué te interesa

**Una portada en lugar de veinte.** Para saber qué pasa hay que abrir muchos periódicos, y en todos
aparecen las mismas noticias. La Redacción hace esa ronda por ti y te da el resultado en una sola
página.

**Ver el mismo hecho desde varios ángulos.** Cada medio elige sus palabras, lo que destaca y lo que
calla. Con los titulares de una misma noticia juntos, la diferencia se ve de un vistazo: qué verbo
usa cada uno, a quién pone de sujeto, quién lo lleva en portada y quién lo esconde. Es la forma más
rápida de leer la prensa con criterio propio.

**Saber qué es importante de verdad.** Si una noticia abre todas las portadas, es la noticia del día.
Si solo la da un medio, también es un dato. La portada combinada mide el consenso de la prensa, no el
de un solo periódico.

**Sin algoritmo ajeno.** El orden lo decide una fórmula que ves y ajustas, con tus datos en tu
servidor. Nadie más sabe qué lees.

**Barato.** La IA solo trabaja con titulares, no con artículos enteros. Con un modelo económico, un
mes de uso cuesta unos pocos dólares, y la página «Consumo IA» te enseña el gasto al día.

## Capturas

**Una historia:** cómo la titula cada periódico, por qué sale donde sale y con qué peso.

![Historia con los titulares de cada medio](docs/capturas/historia.png)

| | |
|---|---|
| ![Vista personalizada](docs/capturas/vista.png) | ![Opinión](docs/capturas/opinion.png) |
| Una vista creada con una frase | Opinión, por medio |
| ![Resumen del día](docs/capturas/resumen.png) | ![Periódicos](docs/capturas/periodicos.png) |
| Resumen del día | Añadir un periódico solo con su dirección |
| ![Motor de IA](docs/capturas/motor-ia.png) | ![Consumo IA](docs/capturas/consumo.png) |
| Elegir proveedor y modelo de IA | Consumo y saldo de la IA |
| ![Ajustes del usuario](docs/capturas/ajustes.png) | |
| Ajustes de cada lector | |

## Instalación

Necesitas [Docker](https://docs.docker.com/get-docker/) y una clave de alguno de estos proveedores de
IA: [OpenCode Go](https://opencode.ai), [OpenRouter](https://openrouter.ai),
[DeepSeek](https://platform.deepseek.com) o [Anthropic](https://console.anthropic.com). Para los
embeddings hace falta OpenCode Go u OpenRouter.

1. Descarga el programa y prepara la configuración:
   ```sh
   git clone https://github.com/jaimealekos/laredaccion.git
   cd laredaccion
   cp deploy/env.example .env
   ```
2. Edita `.env`: pon el usuario y el correo del administrador.
3. Arranca:
   ```sh
   docker compose up -d
   ```
4. Busca en el registro el enlace para poner tu contraseña y ábrelo:
   ```sh
   docker compose logs laredaccion | grep invitacion
   ```
5. Entra en http://localhost:8098 → **Ajustes → Administración → Motor de IA**, pega tu clave y elige
   el modelo. La primera recogida empieza sola.

Para actualizar: `git pull && docker compose up -d --build`. Los datos se guardan en el volumen de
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

¿Has encontrado un fallo de seguridad? Abre un aviso privado en la pestaña *Security* del repositorio
en lugar de una incidencia pública.

## Desarrollo

- `backend/`: Python 3.12, FastAPI y SQLite. Solo expone la API JSON de [`docs/API.md`](docs/API.md).
- `frontend/`: HTML, CSS y JavaScript sin compilación; solo habla con esa API.
- `config/`: periódicos de partida (`sources.yaml`) y valores por defecto (`settings.yaml`).
- Arquitectura: [`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md).

```sh
cd backend && python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
LAREDACCION_AI_DISABLED=1 .venv/bin/python -m laredaccion.main     # http://localhost:8098
.venv/bin/python -m pytest -q && node --test ../frontend/tests/
```

## Licencia

[MIT](LICENSE).

</div>
