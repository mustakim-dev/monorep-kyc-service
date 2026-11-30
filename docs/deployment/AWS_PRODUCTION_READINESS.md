# FEONK — AWS Production Readiness Assessment

**Audit Date:** 2026-11-30  
**Current Deployment:** `docker-compose.yml` (`lite`, `full`, `monitoring` profiles)  
**Target Production Architecture:** AWS ECS Fargate + Amazon RDS PostgreSQL + ElastiCache Redis + Amazon S3 + AWS KMS + AWS Secrets Manager + ALB + AWS WAF + Private VPC + ECR + Amazon MSK (optional).

---

## 1. Current Docker Infrastructure Defects Observed

1. **Docker `feonk-minio` Port Mismatch (`docker-compose.yml` lines 36–42 & 68):** `adobe/s3mock:latest` listens on container port `9090`, but `feonk-api` sets `MINIO_ENDPOINT: feonk-minio:9000`.
2. **Missing Workers in Compose:** `feonk-ocr-worker` is defined, but `feonk-verification-worker` and `feonk-audit-worker` are absent from `docker-compose.yml`.
3. **Anonymous Grafana Access:** `GF_AUTH_ANONYMOUS_ENABLED=true` and `admin/admin` credentials are enabled in `docker-compose.yml`.
4. **Local File Storage Instead of S3 Client:** `services/api/src/core/storage.py` writes uploaded bytes to `./storage/` via `save_bytes()` rather than uploading to S3/MinIO via `boto3`/S3 HTTP client.
5. **Process-Local State:** `ReviewerLockManager` (`reviews.py`), `_OTP_SESSIONS` (`digilocker.py`), and `CircuitBreaker` (`providers.py`) store state in process memory, which breaks across multiple ECS Fargate tasks.

---

## 2. Target AWS Architecture & Readiness Checklist

| AWS Component | Purpose | Readiness Status | Required Action |
|---|---|---|---|
| **VPC (Public + Private Subnets, NAT Gateway)** | Isolate ECS, RDS, Redis, MSK from internet | **Not Provisioned** | Author Terraform/CDK IaC in `infra/aws/` |
| **ALB + AWS WAF + ACM TLS** | TLS 1.2/1.3 termination, OWASP WAF rules, rate limiting | **Not Provisioned** | Attach ACM cert, disable HTTP, enforce WAF rate limits |
| **Amazon ECS Fargate + ECR** | Run `feonk-api` & worker tasks (`ocr`, `verification`, `audit`) | **Dockerfiles exist** | Harden non-root Dockerfiles, add healthchecks, task IAM roles |
| **Amazon RDS PostgreSQL 16 (Multi-AZ)** | Primary DB with automated backups & PITR | **Schema ready** | Enable Multi-AZ, KMS encryption, 35-day PITR, IAM/Secrets rotation |
| **Amazon ElastiCache Redis (TLS)** | Shared idempotency cache, distributed reviewer locks, JWT revocation | **Idempotency wired** | Move `ReviewerLockManager` & OTP sessions to Redis |
| **Amazon S3 (Private Bucket + SSE-KMS)** | Tenant-partitioned document storage (`tenants/{id}/...`) | **SigV4 presign only** | Replace local `save_bytes()` with S3 `PutObject`/`GetObject` + Block Public Access + 180d/5yr lifecycle |
| **AWS KMS & Secrets Manager** | Envelope encryption CMK & secret rotation (`JWT_SECRET`, `AUDIT_HMAC_KEY`, provider keys) | **Not Integrated** | Replace static `.env` secrets with Secrets Manager / KMS |
| **CloudWatch Logs & Alarms** | 180-day log retention in `ap-south-1` (Mumbai) for India data residency | **JSON logger ready** | Ship stdout JSON logs to CloudWatch in `ap-south-1` |
| **Amazon MSK (Optional)** | Managed Kafka for `full` profile async outbox | **Outbox ready** | Enable TLS/IAM auth in `AIOKafkaProducer` |
