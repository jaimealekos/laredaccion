# Registro de cambios

## 0.4

**Antes de actualizar desde la 0.3 o anterior.** El programa ha pasado a la carpeta `app/`. Tras `git pull`:

1. Mueve la configuración: `mv .env app/`. Si usas el túnel de twikit, también `mv tunnel app/`.
2. Lanza las órdenes desde `app/`: `cd app && docker compose up -d --build`.

El volumen de datos es el mismo si la carpeta del repositorio se llama `laredaccion`. Con otro nombre, Docker creó
el volumen `<carpeta>_laredaccion_datos`: indica ese proyecto en cada orden con `docker compose -p <carpeta>`.

- Redacción propia: titular, entradilla y cuerpo de las noticias de portada, a partir del texto de varias fuentes.
- Orden por la atención actual de los medios y la trascendencia de la noticia.
- Segunda portada y secciones Nacional, Internacional y Editorial.
- Opinión agrupada por debates, con barra de posturas y viñetas.
- La Liga y la Champions en Deportes: resúmenes en vídeo, clasificación y crónicas.
- Ficha de noticia con galería de fotos, cambios de titular y hora de llegada de cada medio.
- Dirección propia y tarjeta al compartir cada noticia.
- Noticias leídas marcadas e interruptor «Solo nuevas».
- Instalable como aplicación web, con icono propio.
- EFE, Europa Press y otros medios nuevos.
- X: resumen diario con imagen y aviso de cada noticia que entra en portada.
- Correcciones de seguridad en límites de acceso, descargas, cookies y túnel.
- Página «Acerca de» y logotipo nuevo.

## 0.3

- Titulares reescritos con IA.
- Clasificación de noticias, API pública de solo lectura, bot de X y revistas.

## 0.2

- Primera versión pública.
