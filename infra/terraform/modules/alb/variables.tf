variable "name" {
  description = "Name for the ALB and target group (max 32 chars), e.g. \"journaly-dev\"."
  type        = string
}

variable "vpc_id" {
  description = "VPC for the security group and target group."
  type        = string
}

variable "vpc_cidr_block" {
  description = "VPC range; the ALB may only send traffic into it."
  type        = string
}

variable "public_subnet_ids" {
  description = "Public subnets in at least 2 AZs (an ALB requirement)."
  type        = list(string)
}

variable "target_port" {
  description = "Port the app listens on inside the container."
  type        = number
  default     = 8000
}

variable "health_check_path" {
  description = "Path the ALB polls; must return 200 without touching dependencies."
  type        = string
  default     = "/health"
}

variable "enable_https" {
  description = "Add an HTTPS listener (and redirect HTTP to it). Requires certificate_arn."
  type        = bool
  default     = false
}

variable "certificate_arn" {
  description = "ACM certificate for HTTPS. Only used when enable_https is true."
  type        = string
  default     = null
}

variable "deletion_protection" {
  description = "Refuse to delete the ALB until this is turned off."
  type        = bool
  default     = false
}
