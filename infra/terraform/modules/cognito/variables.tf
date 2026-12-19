variable "name" {
  description = "Name for the user pool, e.g. \"journaly-dev\"."
  type        = string
}

variable "deletion_protection" {
  description = "Refuse to delete the user pool (and all its users) while true. Use true anywhere with real users."
  type        = bool
  default     = true
}

variable "token_validity_minutes" {
  description = "Lifetime of access and ID tokens. Cognito allows 5 minutes to 24 hours."
  type        = number
  default     = 60

  validation {
    condition     = var.token_validity_minutes >= 5 && var.token_validity_minutes <= 1440
    error_message = "token_validity_minutes must be between 5 and 1440."
  }
}

variable "refresh_token_validity_days" {
  description = "How long a user stays signed in without entering their password again."
  type        = number
  default     = 30
}
