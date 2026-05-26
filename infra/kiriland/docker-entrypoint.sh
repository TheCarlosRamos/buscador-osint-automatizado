#!/bin/sh
set -eu

mkdir -p /etc/nginx/certs

if [ ! -f /etc/nginx/certs/fullchain.pem ] || [ ! -f /etc/nginx/certs/privkey.pem ]; then
    openssl req -x509 -nodes -newkey rsa:2048 -days 365 \
        -keyout /etc/nginx/certs/privkey.pem \
        -out    /etc/nginx/certs/fullchain.pem \
        -subj   "/CN=kiriland.unb.br" \
        -addext "subjectAltName=DNS:kiriland.unb.br,DNS:localhost,IP:127.0.0.1"
    echo "Self-signed cert generated for kiriland.unb.br"
fi

exec nginx -g 'daemon off;'
