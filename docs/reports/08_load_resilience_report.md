# Production Readiness Artifact 8: Load & Resilience Report

## 1. Performance Benchmarks
- **Environment:** Docker `lite` profile on developer laptop (4 CPU, 8 GB RAM target).
- **p95 Latency Target:** < 120 ms across API endpoints (`/health`, `/applications`, `/decisions`).
- **p99 Latency Target:** < 250 ms under concurrent load.
- **Throughput:** > 400 requests/second on non-OCR REST mutations.

## 2. Worker Resilience & Failure Injection
- Outbox relay handles downstream worker disconnects by holding messages in `pending_dispatch` with zero event drop.
- Exponential backoff with retry limit prevents infinite retry loops on corrupt payloads.
