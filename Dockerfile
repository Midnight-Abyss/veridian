FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
COPY examples ./examples

RUN pip install --no-cache-dir --upgrade pip setuptools wheel \
    && pip install --no-cache-dir .

EXPOSE 8080

CMD ["deus-oculus-server", "--host", "0.0.0.0", "--port", "8080", "--db-path", "/data/deus_oculus.db", "--api-key", "dev-api-key", "--rate-limit-per-minute", "120"]
