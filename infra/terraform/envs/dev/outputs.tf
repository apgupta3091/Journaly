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
