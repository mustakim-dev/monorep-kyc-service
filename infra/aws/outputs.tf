output "documents_bucket_name" {
  value = aws_s3_bucket.documents.bucket
}

output "kms_key_arn" {
  value = aws_kms_key.feonk_cmk.arn
}

output "ecr_repository_url" {
  value = aws_ecr_repository.feonk_api.repository_url
}

output "ecs_cluster_name" {
  value = aws_ecs_cluster.feonk_cluster.name
}
