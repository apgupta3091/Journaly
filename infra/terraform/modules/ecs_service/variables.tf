variable "name" {
  description = "Name for the cluster, service, roles, and log group, e.g. \"journaly-dev-api\"."
  type        = string
}

variable "image" {
  description = "Full image reference, e.g. <ecr-url>:<git-sha>."
  type        = string
}

variable "cpu" {
  description = "Task CPU units (256 = 0.25 vCPU, the Fargate minimum)."
  type        = number
  default     = 256
}

variable "memory" {
  description = "Task memory in MiB (512 is the minimum for 0.25 vCPU)."
  type        = number
  default     = 512
}

variable "cpu_architecture" {
  description = "X86_64 or ARM64; must match the image."
  type        = string
  default     = "X86_64"

  validation {
    condition     = contains(["X86_64", "ARM64"], var.cpu_architecture)
    error_message = "cpu_architecture must be X86_64 or ARM64."
  }
}

variable "desired_count" {
  description = "How many tasks to keep running. 0 stops all tasks (and their cost)."
  type        = number
  default     = 1
}

variable "container_port" {
  description = "Port the app listens on."
  type        = number
  default     = 8000
}

variable "environment" {
  description = "Plain (non-secret) environment variables for the container."
  type        = map(string)
  default     = {}
}

variable "secrets" {
  description = "Env vars filled from Secrets Manager at start-up. json_key selects one field of a JSON secret."
  type = map(object({
    secret_arn = string
    json_key   = optional(string)
  }))
  default = {}
}

variable "vpc_id" {
  description = "VPC for the task security group."
  type        = string
}

variable "subnet_ids" {
  description = "Subnets to run tasks in."
  type        = list(string)
}

variable "assign_public_ip" {
  description = "Give each task a public IP. Needed in public subnets without NAT, so tasks can reach ECR and other AWS APIs."
  type        = bool
  default     = false
}

variable "alb_security_group_id" {
  description = "Only this security group may reach the container port."
  type        = string
}

variable "target_group_arn" {
  description = "ALB target group to register tasks in."
  type        = string
}

variable "log_retention_days" {
  description = "How long CloudWatch keeps container logs."
  type        = number
  default     = 14
}

variable "container_insights" {
  description = "Per-task CloudWatch metrics (billed as custom metrics)."
  type        = bool
  default     = false
}
