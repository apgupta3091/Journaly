output "bucket_name" {
  description = "Audio bucket name (JOURNALY_AUDIO_BUCKET)."
  value       = aws_s3_bucket.this.id
}

output "bucket_arn" {
  description = "Audio bucket ARN, for IAM policies."
  value       = aws_s3_bucket.this.arn
}
