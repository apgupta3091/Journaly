output "cluster_name" {
  description = "ECS cluster name."
  value       = aws_ecs_cluster.this.name
}

output "service_name" {
  description = "ECS service name (for `aws ecs update-service --force-new-deployment`)."
  value       = aws_ecs_service.this.name
}

output "task_definition_family" {
  description = "Task definition family; CD registers new revisions of it."
  value       = aws_ecs_task_definition.this.family
}

output "security_group_id" {
  description = "The tasks' security group (allowed into RDS)."
  value       = aws_security_group.this.id
}

output "task_role_name" {
  description = "Role the app runs as; attach S3/Bedrock policies to it."
  value       = aws_iam_role.task.name
}

output "task_role_arn" {
  description = "ARN of the task role."
  value       = aws_iam_role.task.arn
}

output "execution_role_arn" {
  description = "ARN of the execution role (CD needs iam:PassRole on both roles)."
  value       = aws_iam_role.execution.arn
}

output "log_group_name" {
  description = "CloudWatch log group with the container's stdout/stderr."
  value       = aws_cloudwatch_log_group.this.name
}
