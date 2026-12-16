# envs/dev is a "root module": the folder you run `terraform init/plan/apply` in. It wires
# reusable modules together and holds the state for the dev environment. A future envs/prod
# would be a sibling folder with its own state, so a mistake in dev can't touch prod.

terraform {
  # Same floor as the modules: 1.10+ for S3-native locking.
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Remote state in the bucket created by ../../bootstrap. The block is deliberately empty
  # ("partial configuration"): backend blocks can't use variables, and the bucket name embeds
  # the AWS account ID, which we keep out of git. The values come from backend.hcl instead:
  #   cp backend.hcl.example backend.hcl   # then fill in the bucket name
  #   terraform init -backend-config=backend.hcl
  backend "s3" {}
}

provider "aws" {
  region = var.region

  # Tag everything for cost allocation and so you can tell, in the console, which resources
  # Terraform owns (and therefore must not be edited by hand).
  default_tags {
    tags = {
      Project   = var.project
      Env       = var.env
      ManagedBy = "terraform"
    }
  }
}
