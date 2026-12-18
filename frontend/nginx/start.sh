#!/bin/sh
set -eu
echo "${API_HOST:?Set API_HOST to the Cloud Run API hostname}" | grep -Eq '^[a-z0-9-]+(\.[a-z0-9-]+)*\.run\.app$' || exit 1
echo "$PORT" | grep -Eq '^[0-9]+$' || exit 1
envsubst '${PORT} ${API_HOST}' < /etc/nginx/lyor.template >/tmp/lyor.conf
exec nginx -c /tmp/lyor.conf -g 'daemon off;'
