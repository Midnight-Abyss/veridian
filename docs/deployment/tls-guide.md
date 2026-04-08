# TLS / HTTPS Deployment Guide

Deus Oculus runs on plain HTTP (port 8080). In production, **always** terminate
TLS at a reverse proxy in front of the API.

---

## Option 1: Caddy (Recommended — Zero-Config HTTPS)

Caddy obtains and renews Let's Encrypt certificates automatically.

```Caddyfile
# /etc/caddy/Caddyfile
api.your-domain.com {
    reverse_proxy localhost:8080 {
        header_up X-Forwarded-For {remote}
        header_up X-Real-IP {remote}
        health_uri /health
        health_interval 15s
    }
    log {
        output file /var/log/caddy/deus-oculus.log
        format json
    }
}
```

```bash
sudo systemctl restart caddy
```

---

## Option 2: Nginx

```nginx
# /etc/nginx/conf.d/deus-oculus.conf
server {
    listen 443 ssl http2;
    server_name api.your-domain.com;

    ssl_certificate     /etc/letsencrypt/live/api.your-domain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/api.your-domain.com/privkey.pem;
    ssl_protocols       TLSv1.3 TLSv1.2;
    ssl_ciphers         ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256;

    # Security headers
    add_header Strict-Transport-Security "max-age=63072000; includeSubDomains" always;
    add_header X-Frame-Options DENY;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;

        # Timeouts
        proxy_connect_timeout 10s;
        proxy_read_timeout 30s;
    }

    location /health {
        proxy_pass http://127.0.0.1:8080/health;
        access_log off;
    }
}

# HTTP → HTTPS redirect
server {
    listen 80;
    server_name api.your-domain.com;
    return 301 https://$host$request_uri;
}
```

---

## Option 3: Traefik (Docker / Kubernetes)

```yaml
# docker-compose.yml addition
services:
  traefik:
    image: traefik:v3
    command:
      - "--entrypoints.web.address=:80"
      - "--entrypoints.websecure.address=:443"
      - "--certificatesresolvers.le.acme.email=admin@your-domain.com"
      - "--certificatesresolvers.le.acme.storage=/acme.json"
      - "--certificatesresolvers.le.acme.httpchallenge.entrypoint=web"
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro
      - ./acme.json:/acme.json

  deus-oculus:
    labels:
      - "traefik.http.routers.api.rule=Host(`api.your-domain.com`)"
      - "traefik.http.routers.api.tls.certresolver=le"
      - "traefik.http.services.api.loadbalancer.server.port=8080"
```

---

## Kubernetes Ingress

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: deus-oculus-api
  namespace: deus-oculus
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt-prod
spec:
  tls:
    - hosts:
        - api.your-domain.com
      secretName: deus-oculus-tls
  rules:
    - host: api.your-domain.com
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: deus-oculus-api
                port:
                  number: 80
```

---

## Verification

```bash
# Test TLS handshake
curl -vI https://api.your-domain.com/health

# Verify HSTS header
curl -sI https://api.your-domain.com/health | grep -i strict

# Check certificate expiry
echo | openssl s_client -servername api.your-domain.com -connect api.your-domain.com:443 2>/dev/null | openssl x509 -noout -dates
```
