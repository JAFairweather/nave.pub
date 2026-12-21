#!/bin/sh
# Copy Caddy's Let's Encrypt certificate for $MQTT_DOMAIN into place, start Mosquitto,
# and exit (so Docker restarts us with the new files) when Caddy renews the certificate.
set -eu
D="${MQTT_DOMAIN:?set MQTT_DOMAIN}"
find_cert() { find /caddy/caddy/certificates -path "*/$D/$D.crt" 2>/dev/null | head -n1; }
mkdir -p /mosquitto/certs
i=0
until [ -n "$(find_cert)" ]; do
  i=$((i+1)); [ $i -gt 60 ] && { echo "no certificate for $D in caddy_data after 10 min"; exit 1; }
  echo "waiting for Caddy to obtain a certificate for $D ..."; sleep 10
done
CRT=$(find_cert); KEY="${CRT%.crt}.key"
cp "$CRT" /mosquitto/certs/cert.pem; cp "$KEY" /mosquitto/certs/key.pem
chown -R mosquitto:mosquitto /mosquitto/certs; chmod 600 /mosquitto/certs/key.pem
[ -f /src/passwd ] || { echo "missing passwd: run deploy/ops/pump-setup.sh on the box"; exit 1; }
# Mosquitto wants its password and ACL files owned by it and not world-readable,
# so copy them out of the read-only mount.
mkdir -p /mosquitto/config
cp /src/mosquitto.conf /src/acl /src/passwd /mosquitto/config/
chown -R mosquitto:mosquitto /mosquitto/config; chmod 700 /mosquitto/config/passwd /mosquitto/config/acl
SUM=$(md5sum "$CRT" | cut -d' ' -f1)
mosquitto -c /mosquitto/config/mosquitto.conf &
PID=$!
# Check every minute, so a broker that dies (e.g. bad config) takes the container down
# with it and Docker restarts it, instead of sitting "Up" with no broker for an hour.
while kill -0 $PID 2>/dev/null; do
  sleep 60
  NEW=$(find_cert)
  if [ -n "$NEW" ] && [ "$(md5sum "$NEW" | cut -d' ' -f1)" != "$SUM" ]; then
    echo "certificate renewed; restarting to load it"; kill $PID; wait $PID || true; exit 0
  fi
done
wait $PID
