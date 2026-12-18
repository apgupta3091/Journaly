variable "name" {
  description = "Repository name, e.g. \"journaly-dev\". One repo holds the single image shared by the API and the Lambda workers."
  type        = string
}

variable "untagged_image_expiry_days" {
  description = "Delete untagged images (leftovers from interrupted pushes or multi-arch builds) after this many days."
  type        = number
  default     = 7
}

variable "max_image_count" {
  description = "Keep only this many most recent images. Older ones are deleted; ECR storage costs $0.10/GB-month."
  type        = number
  default     = 30
}

variable "force_delete" {
  description = "Allow `terraform destroy` to delete the repository even if it still contains images. Handy for a throwaway dev env; keep false anywhere that matters."
  type        = bool
  default     = false
}
