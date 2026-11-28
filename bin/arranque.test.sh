#!/usr/bin/env bash
# arranque.test.sh — the /arranque page is served exactly as its author wrote it.
#
#   bin/arranque.test.sh            # the page in this checkout
#   bin/arranque.test.sh --live     # also the served page at https://nave.pub/arranque/
#
# The page is one HTML file (inline CSS and JS) copied unchanged from the asada-tech repo, branch
# add-bomba-page, commit 66f67d2, arranque/index.html. It is not edited here: a change is made there
# and copied again, and the hash below moves with it. The root file_server serves it; there is no route
# for it in the Caddyfile. Its visits are logged: bin/pagestats.test.sh checks that.
set -u
cd "$(dirname "$0")/.."
page=arranque/index.html
sum=08c8ff364f4984bfa507e23994fdbe4f3f363313eb3f255b3e8c301d5945b786
fail=0
ok()  { printf '  ok   %s\n' "$1"; }
bad() { printf '  FAIL %s\n' "$1"; fail=1; }

echo "page: $page"
[ -f "$page" ] || { bad "$page exists"; exit 1; }
if [ "$(sha256sum < "$page" | cut -d' ' -f1)" = "$sum" ]; then ok 'unchanged from the source commit'; else bad 'unchanged from the source commit'; fi
# Spanish is the default: the script picks English only for #en. All text is filled in by the script.
if grep -qF '<html lang="es">' "$page" && grep -qF "let L=location.hash==='#en'?'en':'es'" "$page"; then ok 'opens in Spanish unless the address ends in #en'; else bad 'opens in Spanish unless the address ends in #en'; fi
if grep -qF '<title>Volver a arrancar el agua</title>' "$page" && grep -qF 'es:{h1:"Volver a arrancar el agua"' "$page" && grep -qF 'en:{h1:"Restarting the water"' "$page"; then ok 'Spanish title, and Spanish and English headings, are in the page'; else bad 'Spanish title, and Spanish and English headings, are in the page'; fi
# Four ways to restart, in each language, and a town tank over 35 house tanks.
if grep -qF 'md:["Todo abierto","Llaves a la mitad","Llaves apenas abiertas","Por sectores"]' "$page" && grep -qF 'md:["All open","Valves half open","Valves barely open","By sectors"]' "$page" && grep -qF 'const N=35,ROWS=5,' "$page"; then ok 'four buttons in each language, 35 house tanks'; else bad 'four buttons in each language, 35 house tanks'; fi
# It says its numbers are assumptions, in both languages.
if grep -qF 'foot:"Supuestos: 35 casas' "$page" && grep -qF 'foot:"Assumptions: 35 houses' "$page"; then ok 'says its numbers are assumptions'; else bad 'says its numbers are assumptions'; fi
# The only request to another site is the Google Fonts stylesheet.
out=$(grep -oE '(src|href|action)="(https?:)?//[^"]*"|url\((https?:)?//[^)]*\)|@import[^;]*|fetch\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource|import\(' "$page" | grep -vE '^href="https://fonts\.googleapis\.com/css2\?' || true)
if [ -z "$out" ]; then ok 'no outside request but Google Fonts'; else bad "no outside request but Google Fonts (found: $out)"; fi
# Served by the root file_server alone: no route or header names it.
# The visit log's two matcher lines name it (bin/pagestats.test.sh checks those); nothing else may.
if grep -v '^[[:space:]]*#' deploy/caddy/Caddyfile | grep -vE '^[[:space:]]*@(pages|notpages) (not )?path ' | grep -q 'arranque'; then bad 'no Caddyfile route names /arranque'; else ok 'no Caddyfile route names /arranque'; fi

if [ "${1:-}" = --live ]; then
	url=https://nave.pub/arranque
	echo "live: $url/"
	t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
	code=$(curl -s -m 20 -o "$t/body" -D "$t/head" -w '%{http_code}' "$url/")
	if [ "$code" = 200 ]; then ok '/arranque/ answers 200'; else bad "/arranque/ answers 200 (got $code)"; fi
	if grep -qiE '^content-type: *text/html' "$t/head"; then ok 'content-type is text/html'; else bad 'content-type is text/html'; fi
	if cmp -s "$t/body" "$page"; then ok 'served page is byte-identical to this checkout'; else bad 'served page is byte-identical to this checkout'; fi
	redir=$(curl -s -m 20 -o /dev/null -w '%{http_code} %{redirect_url}' "$url")
	case $redir in 30[1278]\ "$url/") ok "/arranque redirects to the slash form (${redir%% *})" ;; *) bad "/arranque redirects to the slash form (got $redir)" ;; esac
	code=$(curl -s -m 20 -L -o "$t/followed" -w '%{http_code}' "$url")
	if [ "$code" = 200 ] && cmp -s "$t/followed" "$page"; then ok '/arranque, followed, is the page (200)'; else bad "/arranque, followed, is the page (got $code)"; fi
fi

if [ "$fail" = 0 ]; then echo "arranque: ok"; else echo "arranque: FAILED"; exit 1; fi
