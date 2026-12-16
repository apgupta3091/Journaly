variable "name" {
  description = "Name prefix for every resource, e.g. \"journaly-dev\"."
  type        = string
}

variable "cidr_block" {
  description = "IPv4 range for the whole VPC. /16 gives 65k addresses: room to grow, and it doesn't overlap the 172.17.x range Docker uses locally."
  type        = string
  default     = "10.0.0.0/16"
}

variable "az_count" {
  description = "How many Availability Zones to spread subnets across. ALB and RDS subnet groups both require at least 2."
  type        = number
  default     = 2

  validation {
    condition     = var.az_count >= 2 && var.az_count <= 4
    error_message = "az_count must be between 2 and 4."
  }
}

variable "enable_nat_gateway" {
  description = "Give private subnets outbound internet access via NAT gateway(s). Costs ~$32/month per NAT gateway plus $0.045/GB processed."
  type        = bool
  default     = false
}

variable "single_nat_gateway" {
  description = "When NAT is enabled, use one shared NAT gateway (cheap, but a single-AZ failure point) instead of one per AZ (highly available, ~$32/month each)."
  type        = bool
  default     = true
}
