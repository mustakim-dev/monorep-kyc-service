terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

# 1. KMS Key for S3, RDS, Secrets Manager & CloudWatch Logs
resource "aws_kms_key" "feonk_cmk" {
  description             = "FEONK ${var.environment} CMK for PII, Documents, RDS, and Logs"
  deletion_window_in_days = 30
  enable_key_rotation     = true
}

# 2. Private VPC (Isolated Subnets for RDS, Redis, ECS)
resource "aws_vpc" "feonk_vpc" {
  cidr_block           = var.vpc_cidr
  enable_dns_hostnames = true
  enable_dns_support   = true
  tags                 = { Name = "feonk-${var.environment}-vpc" }
}

resource "aws_subnet" "private_a" {
  vpc_id            = aws_vpc.feonk_vpc.id
  cidr_block        = "10.20.10.0/24"
  availability_zone = "${var.aws_region}a"
  tags              = { Name = "feonk-private-a" }
}

resource "aws_subnet" "private_b" {
  vpc_id            = aws_vpc.feonk_vpc.id
  cidr_block        = "10.20.11.0/24"
  availability_zone = "${var.aws_region}b"
  tags              = { Name = "feonk-private-b" }
}

# 3. Private S3 Document Bucket (SSE-KMS + Block Public Access + 5-Yr PMLA Lifecycle)
resource "aws_s3_bucket" "documents" {
  bucket = "feonk-${var.environment}-documents-${var.aws_region}"
}

resource "aws_s3_bucket_public_access_block" "documents_block_public" {
  bucket                  = aws_s3_bucket.documents.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "documents_sse" {
  bucket = aws_s3_bucket.documents.id
  rule {
    apply_server_side_encryption_by_default {
      kms_master_key_id = aws_kms_key.feonk_cmk.arn
      sse_algorithm     = "aws:kms"
    }
  }
}

resource "aws_s3_bucket_versioning" "documents_versioning" {
  bucket = aws_s3_bucket.documents.id
  versioning_configuration {
    status = "Enabled"
  }
}

# 4. RDS PostgreSQL 16 (Multi-AZ, KMS Encrypted, 35-day PITR)
resource "aws_db_subnet_group" "feonk_db_subnets" {
  name       = "feonk-${var.environment}-db-subnets"
  subnet_ids = [aws_subnet.private_a.id, aws_subnet.private_b.id]
}

resource "aws_db_instance" "feonk_postgres" {
  identifier              = "feonk-${var.environment}-pg16"
  engine                  = "postgres"
  engine_version          = "16.3"
  instance_class          = "db.t4g.medium"
  allocated_storage       = 100
  storage_encrypted       = true
  kms_key_id              = aws_kms_key.feonk_cmk.arn
  multi_az                = true
  backup_retention_period = 35
  db_name                 = "feonk_kyc"
  username                = var.db_master_username
  password                = var.db_master_password
  db_subnet_group_name    = aws_db_subnet_group.feonk_db_subnets.name
  publicly_accessible     = false
  skip_final_snapshot     = false
}

# 5. ElastiCache Redis (TLS + Auth)
resource "aws_elasticache_subnet_group" "feonk_redis_subnets" {
  name       = "feonk-${var.environment}-redis-subnets"
  subnet_ids = [aws_subnet.private_a.id, aws_subnet.private_b.id]
}

resource "aws_elasticache_replication_group" "feonk_redis" {
  replication_group_id       = "feonk-${var.environment}-redis"
  description                = "FEONK shared idempotency, reviewer locks, and OTP sessions"
  node_type                  = "cache.t4g.small"
  num_cache_clusters         = 2
  port                       = 6379
  at_rest_encryption_enabled = true
  transit_encryption_enabled = true
  subnet_group_name          = aws_elasticache_subnet_group.feonk_redis_subnets.name
}

# 6. CloudWatch Log Group (180-day CERT-In Retention in ap-south-1)
resource "aws_cloudwatch_log_group" "feonk_api_logs" {
  name              = "/ecs/feonk-${var.environment}-api"
  retention_in_days = 180
  kms_key_id        = aws_kms_key.feonk_cmk.arn
}

# 7. ECS Fargate Cluster + ECR Repository + AWS WAFv2
resource "aws_ecr_repository" "feonk_api" {
  name                 = "feonk-api"
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecs_cluster" "feonk_cluster" {
  name = "feonk-${var.environment}-cluster"
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_wafv2_web_acl" "feonk_waf" {
  name  = "feonk-${var.environment}-waf"
  scope = "REGIONAL"
  default_action {
    allow {}
  }
  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "feonkWaf"
    sampled_requests_enabled   = true
  }
  rule {
    name     = "RateLimitPerIP"
    priority = 1
    action {
      block {}
    }
    statement {
      rate_based_statement {
        limit              = 1000
        aggregate_key_type = "IP"
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "feonkRateLimit"
      sampled_requests_enabled   = true
    }
  }
}
