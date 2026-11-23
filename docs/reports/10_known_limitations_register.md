# Production Readiness Artifact 10: Known Limitations Register

## 1. Operational Constraints
1. **Docker Profiles:**
   - On machines with ≤ 8 GB RAM, use `FEONK_PROFILE=lite` and `FEONK_EXECUTION_MODE=sync_dev`.
   - Running full Kafka + PaddleOCR Server simultaneous models requires ≥ 16 GB RAM (`FEONK_PROFILE=full`).
2. **Document Upload Limits:**
   - Maximum upload file size is capped at 25 MB.
   - Allowed MIME types: `application/pdf`, `image/jpeg`, `image/png`, `image/webp`.
3. **Lock Lease TTL:**
   - Reviewer lock lease expires after 15 minutes (900 seconds) if no decision or update occurs.
4. **Outbox Retry Policy:**
   - Outbox messages retry up to 5 times with exponential backoff before being classified as `failed`.
