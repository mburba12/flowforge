#!/bin/sh
# Starts Krov Document Control on macOS or Linux (Docker Desktop / Docker Engine required).
# First start: creates .env with random passwords, builds the app (5-15 minutes, needs
# internet for the build only) and opens http://localhost:3100.
set -eu
cd "$(dirname "$0")"

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is not installed. Install Docker Desktop from https://www.docker.com/products/docker-desktop/ and run this again."
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Docker is not running. Start Docker Desktop, wait until it is running, then run this again."
  exit 1
fi

secret() { od -An -N"${1:-32}" -tx1 /dev/urandom | tr -d ' \n'; }

if [ ! -f .env ]; then
  {
    echo "# Created by start.sh on $(date). Keep this file: it unlocks your data."
    echo "KDC_DB_OWNER_PASSWORD=$(secret 32)"
    echo "KDC_APP_DB_PASSWORD=$(secret 32)"
    echo "KDC_JWT_SECRET=$(secret 48)"
    echo "KDC_PORT=3100"
    if [ -f app/Dockerfile ]; then echo "KDC_SOURCE=./app"; fi
  } > .env
  chmod 600 .env
  echo "Created .env with new random passwords."
fi
PORT=$(sed -n 's/^KDC_PORT=//p' .env)
PORT=${PORT:-3100}

echo "Building and starting Krov Document Control (the first time takes several minutes)..."
docker compose --env-file .env up -d --build

URL="http://localhost:$PORT"
echo "Waiting for $URL ..."
i=0
until curl -fsS "$URL/login" >/dev/null 2>&1; do
  i=$((i + 1))
  if [ "$i" -gt 200 ]; then
    echo "The app did not answer within 10 minutes. Run 'docker compose logs' in this folder to see why."
    exit 1
  fi
  sleep 3
done

echo
echo "  Krov Document Control is running at $URL"
echo "  First time: choose 'Create an account' to make your company workspace."
echo "  Stop it with ./stop.sh; your data is kept until you run ./reset.sh."
echo
if command -v open >/dev/null 2>&1; then open "$URL"; elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$URL"; fi
