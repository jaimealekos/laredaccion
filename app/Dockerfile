# Imagen única: backend FastAPI que también sirve el frontend estático.
# Debian 13 (trixie) trae OpenSSL 3.5: las conexiones salientes (proveedores de IA, periódicos,
# correo) negocian el intercambio de claves híbrido postcuántico X25519MLKEM768 cuando el servidor
# lo admite.
FROM python:3.12-slim-trixie
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Europe/Madrid \
    LAREDACCION_CONFIG_DIR=/app/config LAREDACCION_FRONTEND_DIR=/app/frontend \
    LAREDACCION_DATA_DIR=/data
WORKDIR /app/backend
COPY backend/requirements.txt .
RUN apt-get update \
    && apt-get install -y --no-install-recommends libfribidi0 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir -r requirements.txt \
    && useradd --uid 1000 --no-create-home --shell /usr/sbin/nologin laredaccion \
    && mkdir -p /data && chown laredaccion /data
COPY backend/laredaccion ./laredaccion
COPY config /app/config
COPY frontend /app/frontend
USER laredaccion
EXPOSE 8098
HEALTHCHECK --interval=60s --timeout=5s --start-period=120s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8098/api/v1/session', timeout=4)"
CMD ["python", "-m", "laredaccion.main"]
