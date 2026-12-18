# ECR (Elastic Container Registry) is AWS's private Docker registry. CI builds backend/Dockerfile
# once, pushes it here, and both ECS (API) and Lambda (workers) pull the same image.

resource "aws_ecr_repository" "this" {
  name = var.name

  # IMMUTABLE: once `:abc123` is pushed, that tag can never point at different bytes. CD will
  # tag images with the git SHA, so "what is running?" always has one exact answer and a
  # rollback is just "deploy the previous SHA". (It also means no `:latest` tag games.)
  image_tag_mutability = "IMMUTABLE"

  # Basic scanning checks OS packages for known CVEs on every push, for free.
  image_scanning_configuration {
    scan_on_push = true
  }

  # AES256 (SSE with AWS-managed keys) is free. KMS would let us control/audit the key, at a
  # small cost; not worth it for a container image with no secrets baked in.
  encryption_configuration {
    encryption_type = "AES256"
  }

  force_delete = var.force_delete
}

# Without a lifecycle policy every image ever pushed is stored (and billed) forever.
# Rules are evaluated by priority (lowest number first). A rule with tagStatus "any" must have
# the highest priority number, so the untagged rule goes first.
resource "aws_ecr_lifecycle_policy" "this" {
  repository = aws_ecr_repository.this.name

  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Expire untagged images after ${var.untagged_image_expiry_days} days"
        selection = {
          tagStatus   = "untagged"
          countType   = "sinceImagePushed"
          countUnit   = "days"
          countNumber = var.untagged_image_expiry_days
        }
        action = { type = "expire" }
      },
      {
        rulePriority = 2
        description  = "Keep only the ${var.max_image_count} most recent images"
        selection = {
          tagStatus   = "any"
          countType   = "imageCountMoreThan"
          countNumber = var.max_image_count
        }
        action = { type = "expire" }
      },
    ]
  })
}
