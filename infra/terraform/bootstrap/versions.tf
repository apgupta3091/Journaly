# Bootstrap solves a chicken-and-egg problem: every other root module stores its state in an
# S3 bucket, but something has to create that bucket first. This tiny module does exactly that
# and keeps its OWN state locally (terraform.tfstate in this folder, gitignored). You apply it
# once per AWS account and then rarely touch it again.
#
# No `backend` block here on purpose: without one, Terraform uses the "local" backend.

terraform {
  # Pin a minimum Terraform version. 1.10+ is required for S3-native state locking
  # (`use_lockfile`), which envs/* rely on.
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source = "hashicorp/aws"
      # "~> 6.0" means any 6.x but never 7.0: we get bug fixes, but a major version (which may
      # contain breaking changes) is an explicit upgrade. The exact version chosen is recorded
      # in .terraform.lock.hcl.
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = var.region

  # default_tags are added to every resource this provider creates, so cost reports and the
  # console can tell what belongs to Journaly and how it was created.
  default_tags {
    tags = {
      Project   = "journaly"
      Env       = "shared"
      ManagedBy = "terraform"
      Stack     = "bootstrap"
    }
  }
}
