#!/usr/bin/env bash
# friendship.test.sh — the friends' music address must let a phone app sign in and pass nothing else.
#
#   bin/friendship.test.sh            # the friendship.nave.pub block of the Caddyfile in this checkout
#   bin/friendship.test.sh --live     # also the served address (run it where nave.pub is reachable)
#
# Amperfy opens the bare server URL before it tries a login and gives up on a status of 400 or above
# other than 401. The block once answered 404 there, so no friend could sign in (30 Nov 2026). The
# checks below keep / at 200 and keep everything that is not the Subsonic API or the join page closed.
set -u
cd "$(dirname "$0")/.."
caddy=deploy/caddy/Caddyfile
fail=0
ok()  { printf '  ok   %s\n' "$1"; }
bad() { printf '  FAIL %s\n' "$1"; fail=1; }

block=$(sed -n '/^friendship\.nave\.pub {/,/^}/p' "$caddy")
[ -n "$block" ] && ok 'the Caddyfile has a friendship.nave.pub block' || bad 'the Caddyfile has a friendship.nave.pub block'
in_block() { if printf '%s\n' "$block" | grep -qE -- "$1"; then ok "$2"; else bad "$2"; fi; }
in_block '^	@root path /$' 'a matcher for the exact path / only'
if printf '%s\n' "$block" | sed -n '/handle @root {/,/^	}/p' | grep -qE 'respond "ok" 200'; then ok '/ answers 200'; else bad '/ answers 200'; fi
if printf '%s\n' "$block" | sed -n '/handle @root {/,/^	}/p' | grep -qE 'reverse_proxy|file_server|rewrite'; then bad '/ passes nothing on and serves no file'; else ok '/ passes nothing on and serves no file'; fi
[ "$(printf '%s\n' "$block" | grep -c 'reverse_proxy')" = 1 ] && ok 'one reverse_proxy in the block' || bad 'one reverse_proxy in the block'
in_block '^	handle /rest/\* \{$' 'the reverse_proxy is under /rest/* only'
in_block 'respond "refused" 403' 'refused calls answer 403'
if printf '%s\n' "$block" | tail -4 | grep -qE 'respond "not found" 404'; then ok 'the last handle is the 404'; else bad 'the last handle is the 404'; fi

if [ "${1:-}" = "--live" ]; then
	base=${FRIENDSHIP_BASE:-https://friendship.nave.pub}
	code() { curl -s -m 15 -A friendship-test -o /dev/null -w '%{http_code}' "$base$1"; }
	want() { c=$(code "$1"); if [ "$c" = "$2" ]; then ok "live $1 is $2"; else bad "live $1 is $c, wanted $2"; fi; }
	want / 200
	want /rest/ping.view "${FRIENDSHIP_REST:-200}"
	want /rest/createUser.view 403
	want /rest/download.view 403
	want /join 200
	want /app/ 404
	want /auth/login 404
	want /api/song 404
	want /index.html 404
	want //rest 404
fi
[ "$fail" = 0 ] && echo 'friendship: all checks pass' || { echo 'friendship: FAILED'; exit 1; }
