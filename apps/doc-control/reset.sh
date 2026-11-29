#!/bin/sh
# Deletes ALL data of this Krov Document Control copy (documents, records, users).
cd "$(dirname "$0")"
printf "Type DELETE to erase all data of this copy: "; read ok
[ "$ok" = "DELETE" ] || exit 1
docker compose --env-file .env down -v && rm -f .env
