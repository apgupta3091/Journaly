variable "region" {
  description = "AWS region to deploy into."
  type        = string
  default     = "us-east-1"
}

variable "project" {
  description = "Project name, used in resource names and tags."
  type        = string
  default     = "journaly"
}

variable "env" {
  description = "Environment name, used in resource names and tags."
  type        = string
  default     = "dev"
}

variable "enable_nat_gateway" {
  description = "Give private subnets outbound internet via a NAT gateway (~$32/month + data). Off by default in dev to keep the idle bill near zero; PR 9 revisits this with ECS."
  type        = bool
  default     = false
}
