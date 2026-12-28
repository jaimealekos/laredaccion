#!/bin/sh
# Abre un SOCKS5 en 127.0.0.1:1080 (red compartida con la app) hacia TUNNEL_HOST. Si la conexión cae, ssh sale y Docker
# reinicia el contenedor. La clave y el known_hosts viven en ./tunnel (fuera de git).
# Root solo copia la clave (en el servidor es de otro usuario, con permiso 600) a memoria; ssh corre como «tunnel».
set -eu
: "${TUNNEL_HOST:?falta TUNNEL_HOST (usuario@host del otro extremo)}"
: "${TUNNEL_PORT:=22}"
if [ ! -f /tunnel/id_ed25519 ] || [ ! -f /tunnel/known_hosts ]; then
    echo "Faltan /tunnel/id_ed25519 o /tunnel/known_hosts: créalos en ./tunnel (ver deploy/README.md)" >&2
    exit 1
fi
install -m 600 -o tunnel -g tunnel /tunnel/id_ed25519 /run/tunnel/id_ed25519
install -m 644 /tunnel/known_hosts /run/tunnel/known_hosts
exec su-exec tunnel ssh -N -D 127.0.0.1:1080 -p "$TUNNEL_PORT" \
    -i /run/tunnel/id_ed25519 -o IdentitiesOnly=yes -o UserKnownHostsFile=/run/tunnel/known_hosts \
    -o BatchMode=yes -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes \
    -o ServerAliveInterval=30 -o ServerAliveCountMax=3 \
    "$TUNNEL_HOST"
