@echo off
rem Stops Krov Document Control. Your documents and records are kept.
cd /d "%~dp0"
docker compose --env-file .env stop
pause
