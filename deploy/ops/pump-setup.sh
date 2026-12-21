#!/bin/sh
# pump-setup.sh — one-time (idempotent) secrets for the Esterones pump-house services
# (pump-api, pump-bridge, mosquitto; see deploy/pump/README.md). Run on the box:
#
#   sh /root/nave.pub/deploy/ops/pump-setup.sh            # create what's missing, keep the rest
#   sh /root/nave.pub/deploy/ops/pump-setup.sh --rotate esterones-logo   # new password for one user
#
# It writes three box-local, gitignored files and NEVER prints a password, because the
# Ops workflow's log is public on this public repo:
#   deploy/pump.env                 INGEST_TOKEN + the bridge's MQTT_PASS
#   deploy/pump/mosquitto/passwd    hashed broker users
#   deploy/pump-credentials.txt     the installer logins in plain text, mode 600
# Read the logins over your own SSH session only:  cat /root/nave.pub/deploy/pump-credentials.txt
set -eu
DEPLOY=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$DEPLOY"
umask 077
ROTATE=""
[ "${1:-}" = "--rotate" ] && ROTATE="${2:?--rotate needs a user name}"

rnd() { tr -dc 'A-Za-z0-9' </dev/urandom | head -c "${1:-20}"; }
getv() { grep -s "^$1=" "$2" | head -n1 | cut -d= -f2-; }

# 1. pump.env (API token + bridge password)
touch pump.env
[ -n "$(getv INGEST_TOKEN pump.env)" ] || echo "INGEST_TOKEN=$(rnd 40)" >> pump.env
[ -n "$(getv MQTT_PASS pump.env)" ] || echo "MQTT_PASS=$(rnd 24)" >> pump.env
chmod 600 pump.env

# 2. installer logins (plain, box-local) — one line per user: user=password
CRED=pump-credentials.txt
touch "$CRED"; chmod 600 "$CRED"
for u in esterones-logo esterones-test esterones-shelly; do
  if [ "$u" = "$ROTATE" ] || [ -z "$(getv "$u" "$CRED")" ]; then
    grep -v "^$u=" "$CRED" > "$CRED.tmp" || true
    echo "$u=$(rnd 20)" >> "$CRED.tmp"; mv "$CRED.tmp" "$CRED"; chmod 600 "$CRED"
    echo "  set a password for $u"
  fi
done
if [ "$ROTATE" = "pump-bridge" ]; then
  sed -i "s/^MQTT_PASS=.*/MQTT_PASS=$(rnd 24)/" pump.env; echo "  set a new bridge password"
fi

# 3. rebuild the hashed passwd file from the two sources above
PW=pump/mosquitto/passwd
: > "$PW.new"
{
  echo "pump-bridge $(getv MQTT_PASS pump.env)"
  for u in esterones-logo esterones-test esterones-shelly; do echo "$u $(getv "$u" "$CRED")"; done
} | while read -r user pass; do
  printf '%s:%s\n' "$user" "$pass" >> "$PW.new"
done
docker run --rm -v "$DEPLOY/pump/mosquitto:/w" eclipse-mosquitto:2.0.20 \
  sh -c 'mosquitto_passwd -U /w/passwd.new && chmod 644 /w/passwd.new' >/dev/null
mv "$PW.new" "$PW"
echo "  broker users: $(cut -d: -f1 "$PW" | tr '\n' ' ')"

# 4. (re)start the three services so they pick the files up
docker compose up -d --build pump-api pump-bridge mosquitto >/dev/null 2>&1 \
  && echo "  pump services up" || echo "  !! docker compose up failed — run it by hand to see why"
echo "pump-setup done. Logins: cat $DEPLOY/$CRED (over SSH only, never in an Actions log)"
