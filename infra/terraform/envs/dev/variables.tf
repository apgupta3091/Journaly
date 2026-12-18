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
  description = "Give private subnets outbound internet via a NAT gateway (~$32/month + data). Off in dev: API tasks then run in public subnets with a public IP instead (see main.tf). Turn on to move them into private subnets."
  type        = bool
  default     = false
}

# --- API service (PR 9) ---

variable "api_image_tag" {
  description = "Image tag in ECR to run (CD will use the git SHA). Unused while api_desired_count = 0."
  type        = string
  default     = "bootstrap"
}

variable "api_desired_count" {
  description = "Number of API tasks. 0 = nothing running (~$9/month saved per task)."
  type        = number
  default     = 0
}

variable "api_cpu" {
  description = "Fargate CPU units per task (256 = 0.25 vCPU)."
  type        = number
  default     = 256
}

variable "api_memory" {
  description = "Fargate memory per task in MiB."
  type        = number
  default     = 512
}

variable "db_instance_class" {
  description = "RDS instance size."
  type        = string
  default     = "db.t4g.micro"
}

# --- Placeholders filled by PR 11 (S3 audio bucket, Cognito) ---

variable "audio_bucket_name" {
  description = "S3 bucket for audio uploads (JOURNALY_AUDIO_BUCKET). Created in PR 11."
  type        = string
  default     = null
}

variable "cognito_user_pool_id" {
  description = "Cognito user pool ID, e.g. us-east-1_AbC123. Created in PR 11."
  type        = string
  default     = null
}

variable "cognito_app_client_id" {
  description = "Cognito app client ID. Created in PR 11."
  type        = string
  default     = null
}

# --- HTTPS (optional) ---

variable "domain_name" {
  description = "Hostname for the API, e.g. api.example.com. null = HTTP-only ALB."
  type        = string
  default     = null
}

variable "route53_zone_id" {
  description = "Route 53 hosted zone that contains domain_name (needed for cert validation)."
  type        = string
  default     = null

  validation {
    condition     = var.domain_name == null || var.route53_zone_id != null
    error_message = "route53_zone_id is required when domain_name is set."
  }
}
