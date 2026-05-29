@echo off
set HOST=%HOST%
if "%HOST%"=="" set HOST=127.0.0.1

set PORT=%PORT%
if "%PORT%"=="" set PORT=8080

set DB_PATH=%DB_PATH%
if "%DB_PATH%"=="" set DB_PATH=.\data\veridian.db

set VERIDIAN_API_KEY=%VERIDIAN_API_KEY%
if "%VERIDIAN_API_KEY%"=="" set VERIDIAN_API_KEY=dev-api-key

set RATE_LIMIT_PER_MINUTE=%RATE_LIMIT_PER_MINUTE%
if "%RATE_LIMIT_PER_MINUTE%"=="" set RATE_LIMIT_PER_MINUTE=120

set VERIDIAN_JWT_SECRET=%VERIDIAN_JWT_SECRET%
if "%VERIDIAN_JWT_SECRET%"=="" set VERIDIAN_JWT_SECRET=dev-jwt-secret
set VERIDIAN_JWT_ISSUER=%VERIDIAN_JWT_ISSUER%
if "%VERIDIAN_JWT_ISSUER%"=="" set VERIDIAN_JWT_ISSUER=veridian
set VERIDIAN_JWT_AUDIENCE=%VERIDIAN_JWT_AUDIENCE%
if "%VERIDIAN_JWT_AUDIENCE%"=="" set VERIDIAN_JWT_AUDIENCE=veridian-api

if not exist .\data mkdir .\data
set PYTHONPATH=src
python -m veridian.api --host %HOST% --port %PORT% --db-path %DB_PATH% --api-key %VERIDIAN_API_KEY% --rate-limit-per-minute %RATE_LIMIT_PER_MINUTE% --jwt-secret %VERIDIAN_JWT_SECRET% --jwt-issuer %VERIDIAN_JWT_ISSUER% --jwt-audience %VERIDIAN_JWT_AUDIENCE%
