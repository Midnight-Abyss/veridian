# deus_oculus — Dockerfile
FROM python:3.12-slim-bookworm

LABEL maintainer="morningstar"
LABEL org.opencontainers.image.title="deus_oculus"
LABEL org.opencontainers.image.description="AI-powered chaos engineering + advisory platform"

ARG UID=1000 GID=1000

RUN apt-get update && apt-get install -y --no-install-recommends \
    git curl wget python3-pip \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u $UID -g $GID -s /bin/bash engineer \
    && mkdir -p /workspace /home/engineer/.config \
    && chown -R $UID:$GID /workspace

# Install Python deps
COPY deus_oculus/requirements.txt /tmp/reqs.txt 2>/dev/null || true
RUN pip install --no-cache-dir -r /tmp/reqs.txt 2>/dev/null || true \
    && rm -f /tmp/reqs.txt

WORKDIR /workspace
COPY --chown=$UID:$GID deus_oculus/ /workspace/deus_oculus/

USER engineer
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/workspace/deus_oculus/src

CMD ["python3", "-m", "uvicorn", "deus_oculus.api:app", "--host", "0.0.0.0", "--port", "8080"]
