#!/bin/sh
# Run inside the frontend image with --network none.
set -eu
export API_HOST=api-test.run.app PORT=8080
envsubst '${PORT} ${API_HOST}' < /etc/nginx/lyor.template >/tmp/check.conf
sed -i 's|http://169.254.169.254/|http://127.0.0.1:8111/|;s|proxy_pass https://api-test.run.app;|proxy_pass http://127.0.0.1:8112;|; $d' /tmp/check.conf
cat >>/tmp/check.conf <<'NGINX'
server {
 listen 8111;
 location / {
  if ($http_authorization != "") { return 403; }
  if ($http_metadata_flavor != Google) { return 403; }
  return 200 "test.stub.signature";
 }
}
server {
 listen 8112;
 location /api/check {
  if ($http_x_serverless_authorization != "Bearer test.stub.signature") { return 401; }
  if ($http_authorization != "Bearer test-user") { return 403; }
  if ($http_x_webhook_secret != "test-hook") { return 400; }
  return 200 "passed";
 }
}
}
NGINX
nginx -c /tmp/check.conf
wget -qO- http://127.0.0.1:8080/ | grep -q '<div id="root"'
wget -qO- http://127.0.0.1:8080/healthz | grep -q ok
wget -T 5 -O- --header='Authorization: Bearer test-user' --header='X-Webhook-Secret: test-hook' --header='X-Serverless-Authorization: invalid' --post-data='{}' http://127.0.0.1:8080/api/check | grep -q passed
echo 'Static page, health and authenticated proxy OK'
