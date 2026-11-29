@echo off
rem Deletes ALL data of this Krov Document Control copy (documents, records, users).
cd /d "%~dp0"
set /p ok=Type DELETE to erase all data of this copy: 
if not "%ok%"=="DELETE" exit /b 1
docker compose --env-file .env down -v
del .env
pause
