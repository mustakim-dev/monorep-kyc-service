# Production Readiness Artifact 7: Backup & Restore Report

## 1. Point-in-Time Recovery (PITR)
- **Target RPO (Recovery Point Objective):** < 5 minutes via PostgreSQL WAL archiving.
- **Target RTO (Recovery Time Objective):** < 30 minutes to spin up replica and replay outbox state.

## 2. DB / MinIO Object Storage Reconciliation
- Tool: `scripts/backup_restore.py`
- Reconciles MinIO S3 object storage blobs against document database metadata.
- Automated tests assert 100% consistency across application documents and S3 bucket partitions.
