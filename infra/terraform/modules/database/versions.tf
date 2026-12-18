# Child modules declare which providers they need but do NOT configure them (no region, no
# credentials). The calling root module (envs/dev) owns the provider configuration.
terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}
