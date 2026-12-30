#!/bin/zsh
# Starts Trip Sorter. Close this window or press Ctrl+C to stop it.
# On Wi-Fi you share with strangers, "./start.command here" keeps it to this Mac. Phones can't open it then.
host=0.0.0.0
[ "$1" = here ] && host=127.0.0.1
cd "${0:A:h}" || exit 1
export NEXT_TELEMETRY_DISABLED=1
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin"

stop() { echo "$1"; read -k1 "?Press any key to close."; exit 1; }

# This Mac may have several versions of Node, so use the first one that's new enough.
new_enough() { [ -x "$1" ] && "$1" -e 'const [a, b] = process.versions.node.split(".").map(Number); process.exit(a > 20 || (a === 20 && b >= 9) ? 0 : 1)'; }
for node in "$(command -v node)" /opt/homebrew/bin/node /usr/local/bin/node "$HOME"/.nvm/versions/node/*/bin/node(NOn); do
  new_enough "$node" && { export PATH="${node:h}:$PATH"; found=1; break; }
done
[ -n "$found" ] || stop "Trip Sorter needs Node 20.9 or later."
for tool in uv swiftc; do
  command -v $tool >/dev/null || stop "Trip Sorter needs $tool, which isn't installed."
done
for port in 3000 8000; do
  lsof -nP -iTCP:$port -sTCP:LISTEN >/dev/null && stop "Port $port is already in use. Trip Sorter may already be running at http://localhost:3000"
done

set -e
mkdir -p data
echo "Getting ready..."
(cd backend && uv sync --frozen -q)
(cd backend && uv run --frozen python manage.py check_database --copy) || stop
(cd backend && uv run --frozen python manage.py migrate -v 0)
cd frontend
[ node_modules/.package-lock.json -nt package-lock.json ] || npm ci --silent
if [ ! -f .next/BUILD_ID ] || [ -n "$(find app components lib public next.config.ts package.json -newer .next/BUILD_ID 2>/dev/null | head -1)" ]; then
  npm run build
fi
cd ..
set +e

trap 'trap - EXIT INT TERM HUP; kill 0' EXIT INT TERM HUP
(cd backend && exec uv run --frozen waitress-serve --listen=127.0.0.1:8000 --threads=12 --channel-request-lookahead=1 --max-request-body-size=5000000 config.wsgi:application) &
(cd backend && exec uv run --frozen python manage.py worker) &
(cd frontend && exec npx next start -H $host -p 3000) &
(cd frontend && exec node https.mjs $host) &
caffeinate -i -w $$ &

until curl -s -o /dev/null http://localhost:3000/api/me; do sleep 0.5; done
code=$(cd backend && uv run --frozen python manage.py owner_code)
open "http://localhost:3000/pair?code=$code&keep=1"
echo "Trip Sorter is running at http://localhost:3000"
[ "$1" = here ] && echo "Only this Mac can open it." || echo "On a phone, add a person in the app and scan their code."
wait
