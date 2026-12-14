# Build the legacy Go banking demo. This image is not the persistent banking API.
FROM golang:1.22-alpine AS builder

WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /veridian-bank ./cmd/bank

FROM alpine:3.20

RUN apk --no-cache add ca-certificates \
    && addgroup -S app \
    && adduser -S -G app -h /app app

WORKDIR /app
COPY --from=builder --chown=app:app /veridian-bank /app/veridian-bank

USER app:app
EXPOSE 8080

ENV BANK_ENV=development
ENV BANK_HOST=0.0.0.0
ENV BANK_PORT=8080

ENTRYPOINT ["/app/veridian-bank"]
