FROM golang:1.22-alpine AS builder

WORKDIR /app

COPY go.mod go.sum ./
RUN go mod download

COPY . .

RUN CGO_ENABLED=0 GOOS=linux go build -o /veridian-bank ./cmd/bank
RUN CGO_ENABLED=0 GOOS=linux go build -o /veridian-cli ./cmd/veridian

FROM alpine:3.19

RUN apk --no-cache add ca-certificates

WORKDIR /app

COPY --from=builder /veridian-bank .
COPY --from=builder /veridian-cli .

EXPOSE 8080

ENV BANK_HOST=0.0.0.0
ENV BANK_PORT=8080
ENV BANK_DB_URL=postgres://postgres:postgres@db:5432/banking?sslmode=disable

ENTRYPOINT ["/veridian-bank"]
