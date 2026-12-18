output "vpc_id" {
  description = "ID of the dev VPC."
  value       = module.network.vpc_id
}

output "public_subnet_ids" {
  description = "Public subnets (ALB goes here in PR 9)."
  value       = module.network.public_subnet_ids
}

output "private_subnet_ids" {
  description = "Private subnets (RDS, ECS tasks, Lambdas go here)."
  value       = module.network.private_subnet_ids
}

output "ecr_repository_url" {
  description = "Where to push the backend image."
  value       = module.ecr.repository_url
}

output "api_url" {
  description = "Base URL of the API (try <api_url>/health)."
  value       = local.https_enabled ? "https://${var.domain_name}" : "http://${module.alb.dns_name}"
}

output "alb_dns_name" {
  description = "Public DNS name of the load balancer."
  value       = module.alb.dns_name
}

output "ecs_cluster_name" {
  description = "ECS cluster running the API."
  value       = module.api.cluster_name
}

output "ecs_service_name" {
  description = "ECS service for the API."
  value       = module.api.service_name
}

output "api_log_group" {
  description = "CloudWatch log group for API container logs."
  value       = module.api.log_group_name
}

output "api_task_role_name" {
  description = "IAM role the API code runs as (later PRs attach S3/Bedrock access)."
  value       = module.api.task_role_name
}

output "db_address" {
  description = "RDS hostname (only reachable from inside the VPC)."
  value       = module.database.address
}

output "db_master_user_secret_arn" {
  description = "Secrets Manager secret with the DB master username/password."
  value       = module.database.master_user_secret_arn
}
