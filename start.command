#!/bin/zsh
# Starts Trip Sorter. Close this window or press Ctrl+C to stop it.
cd "${0:A:h}" || exit 1
export NEXT_TELEMETRY_DISABLED=1
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
command -v node >/dev/null || { [ -s "$HOME/.nvm/nvm.sh" ] && source "$HOME/.nvm/nvm.sh"; }
for tool in uv node swiftc; do
  command -v $tool >/dev/null || { echo "Trip Sorter needs $tool, which isn't installed."; read -k1; exit 1; }
done
for port in 3000 8000; do
  if lsof -nP -iTCP:$port -sTCP:LISTEN >/dev/null; then
    echo "Port $port is already in use. Trip Sorter may already be running at http://localhost:3000"; read -k1; exit 1
  fi
done

set -e
mkdir -p data
echo "Getting ready..."
(cd backend && uv sync --frozen -q && uv run --frozen python manage.py migrate -v 0)
cd frontend
[ node_modules/.package-lock.json -nt package-lock.json ] || npm ci --silent
if [ ! -f .next/BUILD_ID ] || [ -n "$(find app components lib public next.config.ts package.json -newer .next/BUILD_ID 2>/dev/null | head -1)" ]; then
  npm run build
fi
cd ..
set +e

trap 'trap - EXIT INT TERM HUP; kill 0' EXIT INT TERM HUP
(cd backend && exec uv run --frozen waitress-serve --listen=127.0.0.1:8000 --threads=12 config.wsgi:application) &
(cd backend && exec uv run --frozen python manage.py worker) &
(cd frontend && exec npx next start -H 0.0.0.0 -p 3000) &
caffeinate -i -w $$ &

until curl -s -o /dev/null http://localhost:3000/api/me; do sleep 0.5; done
code=$(cd backend && uv run --frozen python manage.py owner_code)
open "http://localhost:3000/pair?code=$code"
echo "Trip Sorter is running at http://localhost:3000"
echo "On a phone, add a person in the app and scan their code."
wait
