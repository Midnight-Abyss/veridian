$HostAddr = if ($env:HOST) { $env:HOST } else { "127.0.0.1" }
$PortNum = if ($env:PORT) { $env:PORT } else { "8080" }
$DbPath = if ($env:DB_PATH) { $env:DB_PATH } else { ".\data\deus_oculus.db" }
$ApiKey = if ($env:DEUS_OCULUS_API_KEY) { $env:DEUS_OCULUS_API_KEY } else { "dev-api-key" }
$RateLimit = if ($env:RATE_LIMIT_PER_MINUTE) { $env:RATE_LIMIT_PER_MINUTE } else { "120" }
$JwtSecret = if ($env:DEUS_OCULUS_JWT_SECRET) { $env:DEUS_OCULUS_JWT_SECRET } else { "dev-jwt-secret" }
$JwtIssuer = if ($env:DEUS_OCULUS_JWT_ISSUER) { $env:DEUS_OCULUS_JWT_ISSUER } else { "deus-oculus" }
$JwtAudience = if ($env:DEUS_OCULUS_JWT_AUDIENCE) { $env:DEUS_OCULUS_JWT_AUDIENCE } else { "deus-oculus-api" }

New-Item -ItemType Directory -Path ".\data" -Force | Out-Null
$env:PYTHONPATH = "src"
python -m deus_oculus.api --host $HostAddr --port $PortNum --db-path $DbPath --api-key $ApiKey --rate-limit-per-minute $RateLimit --jwt-secret $JwtSecret --jwt-issuer $JwtIssuer --jwt-audience $JwtAudience
