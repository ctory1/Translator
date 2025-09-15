#!/usr/bin/env zsh
set -euo pipefail

# Runs backend (server) and frontend (Vite) together.
# Usage: bash ./dev.sh

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"

if ! command -v npm >/dev/null 2>&1; then
  echo "npm not found in PATH. Ensure Node.js is installed and your shell init (nvm/brew) is loaded."
  echo "Try: 'nvm install --lts && nvm use --lts' or 'brew install node'"
  exit 127
fi

MODE=${1:-dev}
PORT=${PORT:-3001}

if [[ "$MODE" == "preview" ]]; then
  echo "Starting backend (server) and Vite preview (built app)..."
else
  echo "Starting Translator backend (server) and Vite (app)..."
fi

# Force-free the backend port then start
free_port() {
  local p="$1"
  local pids
  pids=$(lsof -t -nP -iTCP:${p} -sTCP:LISTEN 2>/dev/null || true)
  if [[ -n "$pids" ]]; then
    echo "Port ${p} in use by: $pids — sending SIGTERM..."
    echo "$pids" | xargs -r kill -15 2>/dev/null || true
    # wait up to ~3s
    for i in {1..6}; do
      sleep 0.5
      if ! lsof -nP -iTCP:${p} -sTCP:LISTEN >/dev/null 2>&1; then
        break
      fi
    done
    if lsof -nP -iTCP:${p} -sTCP:LISTEN >/dev/null 2>&1; then
      echo "Port ${p} still busy — sending SIGKILL..."
      echo "$pids" | xargs -r kill -9 2>/dev/null || true
    fi
  fi
}

free_port "${PORT}"
( cd "$ROOT_DIR/server" && PORT=${PORT} npm start ) &
SERVER_PID=$!

if [[ "$MODE" == "preview" ]]; then
  echo "Building frontend for preview..."
  # Build with API base baked in, then start preview on 5174
  ( cd "$ROOT_DIR/app" && VITE_API_BASE="http://127.0.0.1:${PORT}" npm run build && npm run preview:local ) &
  APP_PID=$!
  # Wait for preview to bind to 5174
  echo "Waiting for preview server on http://127.0.0.1:5174 ..."
  for i in {1..60}; do
    if lsof -nP -iTCP:5174 -sTCP:LISTEN >/dev/null 2>&1; then
      echo "Frontend (preview): http://127.0.0.1:5174/"
      break
    fi
    sleep 1
  done
else
  # Start frontend dev server on 5173
  ( cd "$ROOT_DIR/app" && npm run dev ) &
  APP_PID=$!
  # Wait for dev server to bind to 5173
  echo "Waiting for dev server on http://127.0.0.1:5173 ..."
  for i in {1..60}; do
    if lsof -nP -iTCP:5173 -sTCP:LISTEN >/dev/null 2>&1; then
      echo "Frontend (dev): http://127.0.0.1:5173/"
      break
    fi
    sleep 1
  done
fi

cleanup() {
  echo "\nShutting down..."
  kill $SERVER_PID $APP_PID 2>/dev/null || true
}
trap cleanup INT TERM EXIT

# macOS ships an older bash without 'wait -n'.
# Poll both processes and exit when either one stops.
while true; do
  if [[ -n "${SERVER_PID}" ]]; then
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
      break
    fi
  fi
  if ! kill -0 "$APP_PID" 2>/dev/null; then
    break
  fi
  sleep 1
done
