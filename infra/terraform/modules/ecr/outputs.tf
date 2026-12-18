output "repository_name" {
  description = "Name of the ECR repository."
  value       = aws_ecr_repository.this.name
}

output "repository_url" {
  description = "Full registry URL to `docker push` to, e.g. 123456789012.dkr.ecr.us-east-1.amazonaws.com/journaly-dev."
  value       = aws_ecr_repository.this.repository_url
}

output "repository_arn" {
  description = "ARN of the repository, for IAM policies (the CD role in PR 10 needs push rights)."
  value       = aws_ecr_repository.this.arn
}
