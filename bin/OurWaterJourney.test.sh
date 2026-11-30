#!/usr/bin/env bash
# OurWaterJourney.test.sh — the /OurWaterJourney film is served exactly as its author wrote it.
#
#   bin/OurWaterJourney.test.sh            # the folder in this checkout
#   bin/OurWaterJourney.test.sh --live     # also the served film at https://nave.pub/OurWaterJourney/
#
# The folder is an exact copy of the asada-tech repo, branch our-water-journey, commit b9b614e,
# OurWaterJourney/: one HTML file (inline CSS and JS) and its narration, 29 MP3 clips in each of es, en,
# de and fr, which the film asks for by relative path (audio/<lang>/<id>.mp3). Nothing is edited here: a
# change is made there and copied again, and bin/OurWaterJourney.sha256 (one line per file) moves with
# it. The root file_server serves it; there is no route for it in the Caddyfile. The capital letters are
# part of the address: the file server matches case, so /ourwaterjourney is not this page. Visits to
# the page are logged and counted on /pagestats (bin/pagestats.test.sh); requests for its clips are not.
set -u
cd "$(dirname "$0")/.."
dir=OurWaterJourney
page=$dir/index.html
list=bin/OurWaterJourney.sha256
fail=0
ok()  { printf '  ok   %s\n' "$1"; }
bad() { printf '  FAIL %s\n' "$1"; fail=1; }

echo "folder: $dir"
[ -f "$page" ] || { bad "$page exists"; exit 1; }
[ -f "$list" ] || { bad "$list exists"; exit 1; }
if (cd "$dir" && sha256sum --quiet -c "../$list" >/dev/null 2>&1); then ok 'every listed file is unchanged from the source commit'; else bad 'every listed file is unchanged from the source commit'; fi
have=$(cd "$dir" && find . ! -type d | LC_ALL=C sort | sed 's#^\./##')
want=$(sed -E 's/^[0-9a-f]{64}  //' "$list" | LC_ALL=C sort)
if [ "$have" = "$want" ]; then ok 'the folder holds the listed files and nothing else'; else bad 'the folder holds the listed files and nothing else'; fi
if [ -z "$(find "$dir" -type l)" ]; then ok 'no symbolic links'; else bad 'no symbolic links'; fi
for l in es en de fr; do
	n=$(find "$dir/audio/$l" -maxdepth 1 -type f -name '*.mp3' | wc -l)
	if [ "$n" = 29 ]; then ok "audio/$l holds 29 MP3 files"; else bad "audio/$l holds 29 MP3 files (found $n)"; fi
done
if grep -qF '<title>El camino del agua</title>' "$page" && grep -qF 'id="go">Empezar' "$page"; then ok 'title and the start button'; else bad 'title and the start button'; fi
if grep -qF "new Audio('audio/'+LANG+'/'+cue.id+'.mp3'" "$page"; then ok 'narration is asked for by relative path'; else bad 'narration is asked for by relative path'; fi
# three.js comes from one pinned version on jsDelivr, through the inline import map.
if grep -qF '<script type="importmap">{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js","three/addons/":"https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/"}}</script>' "$page"; then ok 'three.js 0.160.0 from jsDelivr through the import map'; else bad 'three.js 0.160.0 from jsDelivr through the import map'; fi
# The only other sites named are Google Fonts and that jsDelivr path.
out=$(grep -oE 'https?://[^"'"'"' )<>]+' "$page" | grep -vE '^https://fonts\.googleapis\.com(/css2\?.*)?$|^https://cdn\.jsdelivr\.net/npm/three@0\.160\.0/' | sort -u | tr '\n' ' ')
if [ -z "$out" ]; then ok 'no outside address but Google Fonts and three.js 0.160.0'; else bad "no outside address but Google Fonts and three.js 0.160.0 (found: $out)"; fi
out=$(grep -oE 'fetch\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource' "$page" | sort -u | tr '\n' ' ')
if [ -z "$out" ]; then ok 'sends nothing anywhere'; else bad "sends nothing anywhere (found: $out)"; fi
# Served by the root file_server alone: no route or header names it. Only the visit log's two page lists do,
# and they name the page address alone, so no request for a clip is logged.
if grep -v '^[[:space:]]*#' deploy/caddy/Caddyfile | grep -vE '^[[:space:]]*@(pages|notpages) (not )?path ' | grep -qi 'OurWaterJourney'; then bad 'no Caddyfile route names /OurWaterJourney'; else ok 'no Caddyfile route names /OurWaterJourney'; fi
if grep -v '^[[:space:]]*#' deploy/caddy/Caddyfile | grep -qiE 'OurWaterJourney/[^ ]'; then bad 'the visit log names the page only, not what is under it'; else ok 'the visit log names the page only, not what is under it'; fi

if [ "${1:-}" = --live ]; then
	url=https://nave.pub/OurWaterJourney
	echo "live: $url/"
	t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
	code=$(curl -s -m 20 -o "$t/body" -D "$t/head" -w '%{http_code}' "$url/")
	if [ "$code" = 200 ]; then ok '/OurWaterJourney/ answers 200'; else bad "/OurWaterJourney/ answers 200 (got $code)"; fi
	if grep -qiE '^content-type: *text/html' "$t/head"; then ok 'content-type is text/html'; else bad 'content-type is text/html'; fi
	if cmp -s "$t/body" "$page"; then ok 'served page is byte-identical to this checkout'; else bad 'served page is byte-identical to this checkout'; fi
	if grep -qF 'El camino' "$t/body"; then ok 'served page says El camino'; else bad 'served page says El camino'; fi
	# The page needs inline scripts, the inline import map, jsDelivr and Google Fonts. No policy header is sent today.
	if grep -qiE '^content-security-policy' "$t/head"; then bad 'no Content-Security-Policy header (one would have to allow the page)'; else ok 'no Content-Security-Policy header'; fi
	redir=$(curl -s -m 20 -o /dev/null -w '%{http_code} %{redirect_url}' "$url")
	case $redir in 30[1278]\ "$url/") ok "/OurWaterJourney redirects to the slash form (${redir%% *})" ;; *) bad "/OurWaterJourney redirects to the slash form (got $redir)" ;; esac
	code=$(curl -s -m 20 -L -o "$t/followed" -w '%{http_code}' "$url")
	if [ "$code" = 200 ] && cmp -s "$t/followed" "$page"; then ok '/OurWaterJourney, followed, is the page (200)'; else bad "/OurWaterJourney, followed, is the page (got $code)"; fi
	# Narration: iOS Safari plays a clip only when it is audio/mpeg and a byte range is answered with 206.
	for l in es en de fr; do
		clip=audio/$l/01-intro.mp3
		code=$(curl -s -m 30 -o "$t/clip" -D "$t/head" -w '%{http_code}' "$url/$clip")
		if [ "$code" = 200 ] && grep -qiE '^content-type: *audio/mpeg' "$t/head" && cmp -s "$t/clip" "$dir/$clip"; then ok "$clip is served unchanged as audio/mpeg (200)"; else bad "$clip is served unchanged as audio/mpeg (got $code)"; fi
		code=$(curl -s -m 30 -o "$t/part" -w '%{http_code}' -H 'Range: bytes=0-99' "$url/$clip")
		if [ "$code" = 206 ] && [ "$(wc -c < "$t/part")" = 100 ] && cmp -s -n 100 "$t/part" "$dir/$clip"; then ok "$clip answers a byte range with 206"; else bad "$clip answers a byte range with 206 (got $code)"; fi
	done
	# Every clip the film can ask for is there.
	miss=0
	while read -r f; do
		case $f in *.mp3) [ "$(curl -s -m 30 -o /dev/null -w '%{http_code}' "$url/$f")" = 200 ] || miss=$((miss + 1)) ;; esac
	done <<-EOF
	$want
	EOF
	if [ "$miss" = 0 ]; then ok 'all 116 clips answer 200'; else bad "all 116 clips answer 200 ($miss do not)"; fi
fi

if [ "$fail" = 0 ]; then echo "OurWaterJourney: ok"; else echo "OurWaterJourney: FAILED"; exit 1; fi
