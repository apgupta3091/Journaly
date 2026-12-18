variable "region" {
  description = "AWS region for the state bucket. Keep it the same as the region you deploy to."
  type        = string
  default     = "us-east-1"
}

variable "project" {
  description = "Short project name, used as the bucket name prefix."
  type        = string
  default     = "journaly"
}
