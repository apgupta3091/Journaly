variable "name" {
  description = "Name prefix, e.g. \"journaly-dev\". The bucket becomes <name>-audio-<account_id>-<region>."
  type        = string
}

variable "cors_allowed_origins" {
  description = "Web origins allowed to PUT to presigned URLs, e.g. [\"https://app.example.com\"]. Empty = no CORS rule (native apps don't need one)."
  type        = list(string)
  default     = []
}

variable "noncurrent_version_retention_days" {
  description = "Days an overwritten or deleted audio version is kept (the undo window) before it's permanently removed."
  type        = number
  default     = 7
}

variable "force_destroy" {
  description = "Let `terraform destroy` delete the bucket even if it holds audio. Only for throwaway environments."
  type        = bool
  default     = false
}
