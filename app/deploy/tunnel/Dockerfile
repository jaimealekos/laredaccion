# Túnel SOCKS de salida para twikit.
FROM alpine:3.22
RUN apk add --no-cache openssh-client su-exec \
    && adduser -D -H -h /run/tunnel -s /sbin/nologin tunnel
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh
HEALTHCHECK --interval=60s --timeout=5s --start-period=15s CMD nc -z 127.0.0.1 1080
ENTRYPOINT ["/entrypoint.sh"]
