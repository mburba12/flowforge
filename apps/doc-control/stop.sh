#!/bin/sh
# Stops Krov Document Control. Your documents and records are kept.
cd "$(dirname "$0")" && docker compose --env-file .env stop
