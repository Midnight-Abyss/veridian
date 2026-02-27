@echo off
set HOST=%HOST%
if "%HOST%"=="" set HOST=127.0.0.1

set PORT=%PORT%
if "%PORT%"=="" set PORT=8080

set DB_PATH=%DB_PATH%
if "%DB_PATH%"=="" set DB_PATH=.\data\deus_oculus.db

set DEUS_OCULUS_API_KEY=%DEUS_OCULUS_API_KEY%
if "%DEUS_OCULUS_API_KEY%"=="" set DEUS_OCULUS_API_KEY=dev-api-key

set RATE_LIMIT_PER_MINUTE=%RATE_LIMIT_PER_MINUTE%
if "%RATE_LIMIT_PER_MINUTE%"=="" set RATE_LIMIT_PER_MINUTE=120

set DEUS_OCULUS_JWT_SECRET=%DEUS_OCULUS_JWT_SECRET%
if "%DEUS_OCULUS_JWT_SECRET%"=="" set DEUS_OCULUS_JWT_SECRET=dev-jwt-secret
set DEUS_OCULUS_JWT_ISSUER=%DEUS_OCULUS_JWT_ISSUER%
if "%DEUS_OCULUS_JWT_ISSUER%"=="" set DEUS_OCULUS_JWT_ISSUER=deus-oculus
set DEUS_OCULUS_JWT_AUDIENCE=%DEUS_OCULUS_JWT_AUDIENCE%
if "%DEUS_OCULUS_JWT_AUDIENCE%"=="" set DEUS_OCULUS_JWT_AUDIENCE=deus-oculus-api

if not exist .\data mkdir .\data
set PYTHONPATH=src
python -m deus_oculus.api --host %HOST% --port %PORT% --db-path %DB_PATH% --api-key %DEUS_OCULUS_API_KEY% --rate-limit-per-minute %RATE_LIMIT_PER_MINUTE% --jwt-secret %DEUS_OCULUS_JWT_SECRET% --jwt-issuer %DEUS_OCULUS_JWT_ISSUER% --jwt-audience %DEUS_OCULUS_JWT_AUDIENCE%
