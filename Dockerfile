FROM python:3.11-slim AS builder

WORKDIR /build
COPY pyproject.toml requirements.txt ./
# Install dependencies first for better caching
RUN pip install --no-cache-dir --upgrade pip setuptools wheel \
    && pip install --no-cache-dir . || echo "Ignore core package missing"
COPY src ./src
RUN pip install --no-cache-dir .

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN groupadd --gid 1001 appgroup \
    && useradd --uid 1001 --gid appgroup --shell /bin/false --create-home appuser

WORKDIR /app

COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin/deus-oculus-* /usr/local/bin/
COPY contracts ./contracts
COPY docs/api ./docs/api
COPY examples ./examples

RUN mkdir -p /data && chown appuser:appgroup /data

USER appuser

EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health')" || exit 1

CMD ["deus-oculus-server", "--host", "0.0.0.0", "--port", "8080", "--db-backend", "postgres", "--rate-limit-per-minute", "120"]
