# Platform-Independent Runtime Guide

Veridian can now be run in multiple ways from the same codebase:

## 1) Local Python app (Linux/macOS)

```bash
scripts/run-api.sh
```

## 2) Windows CMD

```cmd
scripts\run-api.cmd
```

## 3) Windows PowerShell

```powershell
./scripts/run-api.ps1
```

## 4) WSL (Ubuntu on Windows)

From WSL shell:

```bash
./scripts/run-api.sh
```

From Windows CMD calling WSL:

```cmd
wsl bash -lc "cd /mnt/c/path/to/veridian && ./scripts/run-api.sh"
```

## 5) Container image (cloud-ready)

Build and run with Docker:

```bash
docker build -t veridian:local .
docker run --rm -p 8080:8080 -v $(pwd)/data:/data veridian:local
```

## 6) Docker Compose (local cloud-like setup)

```bash
docker compose up --build
```

## Runtime configuration

All launchers support the same core environment variables:

- `HOST` (default `127.0.0.1`)
- `PORT` (default `8080`)
- `DB_PATH` (default `./data/veridian.db`)
- `VERIDIAN_API_KEY` (default `dev-api-key`)
- `RATE_LIMIT_PER_MINUTE` (default `120`)
