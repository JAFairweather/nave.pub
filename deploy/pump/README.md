# Esterones pump house: controller → dashboard

The ASADA's pump controller (Siemens LOGO! 8.4, 6ED1052-1MD08-0BA2) reports its own status
over MQTT. Nothing at the pump house runs our code: the LOGO connects out through the
TP-Link LTE router to this box, and the dashboard is at **https://pump.esterones.caudal.earth**.

```
LOGO! 8.4 ──MQTT/TLS :8883──▶ mosquitto ──:1883 (nave net)──▶ pump-bridge ──HTTP──▶ pump-api ◀── Caddy ◀── browser
```

| Service | What it is |
|---|---|
| `mosquitto` | Broker. :8883 TLS with Caddy's Let's Encrypt cert for pump.esterones.caudal.earth (copied at start, restarts itself on renewal). Password only, per-user ACL (`mosquitto/acl`). :1883 is internal. |
| `pump-bridge` | `app/bridge.py`. Parses the LOGO's JSON (`state.reported.<name>.{desc,value}`), keeps the latest value of each tag, posts samples to pump-api: at once on any digital change, plus a snapshot every 60 s. `_ok` = the LOGO has published within 180 s. |
| `pump-api` | `app/main.py`, the telemetry server from the pump-telemetry project: SQLite, run-time accounting, dashboard. `tags.yaml` says which tag is the pump. `/api/ingest` and `/api/admin/*` are closed at Caddy. |

## First run (once)

0. DNS: an A record for `pump.esterones.caudal.earth` pointing at this box (the same address as nave.pub). Caddy can't get the certificate until it resolves, and Mosquitto waits for that certificate.
1. Merge; the deploy builds the images. Mosquitto waits for `passwd` and the certificate.
2. On the box, apply the firewall change so :8883 gets through DOCKER-USER: Ops → run-script → `firewall.sh`.
3. On the box: `sh /root/nave.pub/deploy/ops/pump-setup.sh`. It makes `pump.env`, the broker users and
   `pump-credentials.txt`, and starts the three services. It prints no passwords.
4. Over your own SSH session: `cat /root/nave.pub/deploy/pump-credentials.txt`. Send the installer
   `esterones-test` (for MQTT Explorer at home) and `esterones-logo` (for the controller), privately.
   Don't `cat` it through the Ops workflow: Actions logs on this repo are public.

## LOGO settings (LOGO!Soft Comfort, Tools → Transfer)

- **Cloud connection settings:** general MQTT broker, `pump.esterones.caudal.earth`, port 8883, TLS on with CA
  certificate ISRG Root X1, client ID `esterones-logo`, user `esterones-logo`, publish topic `esterones/logo/pub`.
- **Cloud data transfer settings:** Q1–Q4 and I1–I8 on change; at least one value on a 60 s cycle
  (AI1 if wired, else Q1) so the bridge knows the LOGO is alive. Decimal data format.
- Network: gateway and DNS = the router; NTP on (TLS needs the right clock).
- Saving these puts the LOGO in STOP (the pump stops) until it is set back to RUN.

## Checks

- `pytest -q deploy/pump/tests` (needs `paho-mqtt`): parsing and sampling.
- Live: `docker compose logs --tail 50 mosquitto pump-bridge`; the bridge logs any LOGO message it can't parse.
- Change the pump tag in `tags.yaml`, then `POST /api/admin/recompute` from inside the box
  (`docker compose exec pump-api ...`), since Caddy closes it to the internet.
