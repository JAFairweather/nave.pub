#!/usr/bin/env bash
# OurWaterJourney.test.sh — the /OurWaterJourney page is served exactly as its author wrote it.
#
#   bin/OurWaterJourney.test.sh            # the page in this checkout
#   bin/OurWaterJourney.test.sh --live     # also the served page at https://nave.pub/OurWaterJourney/
#
# The page is one HTML file (inline CSS and JS) copied unchanged from the asada-tech repo, branch
# our-water-journey, commit 8b5d3e8, OurWaterJourney/index.html. It is not edited here: a change is made
# there and copied again, and the hash below moves with it. The root file_server serves it; there is no
# route for it in the Caddyfile. The capital letters are part of the address: the file server matches
# case, so /ourwaterjourney is not this page. Its visits are not logged.
set -u
cd "$(dirname "$0")/.."
page=OurWaterJourney/index.html
sum=3c723f807c3681786f35d725f99b245bcb8b407c91f97405af447d92fb12344b
fail=0
ok()  { printf '  ok   %s\n' "$1"; }
bad() { printf '  FAIL %s\n' "$1"; fail=1; }

echo "page: $page"
[ -f "$page" ] || { bad "$page exists"; exit 1; }
if [ "$(sha256sum < "$page" | cut -d' ' -f1)" = "$sum" ]; then ok 'unchanged from the source commit'; else bad 'unchanged from the source commit'; fi
if grep -qF '<title>The Path of Water, Annotated</title>' "$page" && grep -qF 'id="go">Begin the film</button>' "$page"; then ok 'title and the start button'; else bad 'title and the start button'; fi
# three.js comes from one pinned version on jsDelivr, through the inline import map.
if grep -qF '<script type="importmap">{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js","three/addons/":"https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/"}}</script>' "$page"; then ok 'import map pins three.js 0.160.0 on jsDelivr'; else bad 'import map pins three.js 0.160.0 on jsDelivr'; fi
# The only other sites named are Google Fonts and that jsDelivr path.
out=$(grep -oE 'https?://[^"'"'"' )<>]+' "$page" | grep -vE '^https://fonts\.googleapis\.com(/css2\?.*)?$|^https://cdn\.jsdelivr\.net/npm/three@0\.160\.0/' | sort -u | tr '\n' ' ')
if [ -z "$out" ]; then ok 'no outside address but Google Fonts and three.js 0.160.0'; else bad "no outside address but Google Fonts and three.js 0.160.0 (found: $out)"; fi
out=$(grep -oE 'fetch\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource' "$page" | sort -u | tr '\n' ' ')
if [ -z "$out" ]; then ok 'sends nothing anywhere'; else bad "sends nothing anywhere (found: $out)"; fi
# Served by the root file_server alone: no route, header or log line names it.
if grep -v '^[[:space:]]*#' deploy/caddy/Caddyfile | grep -qi 'OurWaterJourney'; then bad 'no Caddyfile line names /OurWaterJourney'; else ok 'no Caddyfile line names /OurWaterJourney'; fi

if [ "${1:-}" = --live ]; then
	url=https://nave.pub/OurWaterJourney
	echo "live: $url/"
	t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
	code=$(curl -s -m 20 -o "$t/body" -D "$t/head" -w '%{http_code}' "$url/")
	if [ "$code" = 200 ]; then ok '/OurWaterJourney/ answers 200'; else bad "/OurWaterJourney/ answers 200 (got $code)"; fi
	if grep -qiE '^content-type: *text/html' "$t/head"; then ok 'content-type is text/html'; else bad 'content-type is text/html'; fi
	if cmp -s "$t/body" "$page"; then ok 'served page is byte-identical to this checkout'; else bad 'served page is byte-identical to this checkout'; fi
	# The page needs inline scripts, the inline import map, jsDelivr and Google Fonts. No policy header is sent today.
	if grep -qiE '^content-security-policy' "$t/head"; then bad 'no Content-Security-Policy header (one would have to allow the page)'; else ok 'no Content-Security-Policy header'; fi
	redir=$(curl -s -m 20 -o /dev/null -w '%{http_code} %{redirect_url}' "$url")
	case $redir in 30[1278]\ "$url/") ok "/OurWaterJourney redirects to the slash form (${redir%% *})" ;; *) bad "/OurWaterJourney redirects to the slash form (got $redir)" ;; esac
	code=$(curl -s -m 20 -L -o "$t/followed" -w '%{http_code}' "$url")
	if [ "$code" = 200 ] && cmp -s "$t/followed" "$page"; then ok '/OurWaterJourney, followed, is the page (200)'; else bad "/OurWaterJourney, followed, is the page (got $code)"; fi
fi

if [ "$fail" = 0 ]; then echo "OurWaterJourney: ok"; else echo "OurWaterJourney: FAILED"; exit 1; fi
