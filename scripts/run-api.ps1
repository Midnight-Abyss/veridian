$HostAddr = if ($env:HOST) { $env:HOST } else { "127.0.0.1" }
$PortNum = if ($env:PORT) { $env:PORT } else { "8080" }
$DbPath = if ($env:DB_PATH) { $env:DB_PATH } else { ".\data\veridian.db" }
$ApiKey = if ($env:VERIDIAN_API_KEY) { $env:VERIDIAN_API_KEY } else { "dev-api-key" }
$RateLimit = if ($env:RATE_LIMIT_PER_MINUTE) { $env:RATE_LIMIT_PER_MINUTE } else { "120" }
$JwtSecret = if ($env:VERIDIAN_JWT_SECRET) { $env:VERIDIAN_JWT_SECRET } else { "dev-jwt-secret" }
$JwtIssuer = if ($env:VERIDIAN_JWT_ISSUER) { $env:VERIDIAN_JWT_ISSUER } else { "veridian" }
$JwtAudience = if ($env:VERIDIAN_JWT_AUDIENCE) { $env:VERIDIAN_JWT_AUDIENCE } else { "veridian-api" }

New-Item -ItemType Directory -Path ".\data" -Force | Out-Null
$env:PYTHONPATH = "src"
python -m veridian.api --host $HostAddr --port $PortNum --db-path $DbPath --api-key $ApiKey --rate-limit-per-minute $RateLimit --jwt-secret $JwtSecret --jwt-issuer $JwtIssuer --jwt-audience $JwtAudience
