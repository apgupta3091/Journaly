# Who are we? Used to make the bucket name unique. S3 bucket names are GLOBAL across all AWS
# customers, so "journaly-tfstate" is probably taken; appending the account ID and region makes
# a collision practically impossible without hardcoding the account ID in git.
data "aws_caller_identity" "current" {}

locals {
  state_bucket_name = "${var.project}-tfstate-${data.aws_caller_identity.current.account_id}-${var.region}"
}

# ---------------------------------------------------------------------------------------------
# State bucket
# ---------------------------------------------------------------------------------------------
# Locking note: older guides (and our roadmap) pair this bucket with a DynamoDB table used as a
# lock, so two `terraform apply` runs can't write state at the same time. Since Terraform 1.10
# the S3 backend can lock by itself: with `use_lockfile = true` it writes a small `<key>.tflock`
# object using S3 conditional writes (an atomic "create only if absent"). Terraform 1.11 marked
# the DynamoDB option deprecated. So we skip the table: one less resource, nothing extra to pay
# for, and it's what HashiCorp now recommends.
resource "aws_s3_bucket" "state" {
  bucket = local.state_bucket_name

  # Deleting this bucket would orphan every environment's state (Terraform would "forget" all
  # the infrastructure it manages). prevent_destroy makes `terraform destroy` fail loudly here.
  # To really delete it you must remove this line first: a deliberate, reviewable step.
  lifecycle {
    prevent_destroy = true
  }
}

# Versioning keeps every previous state file. If state gets corrupted or a bad apply happens,
# you can restore an older version from the S3 console.
resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id

  versioning_configuration {
    status = "Enabled"
  }
}

# Encrypt state at rest. State can contain secrets (e.g. generated DB passwords), so this is
# non-negotiable. SSE-S3 (AES256) is free and managed by AWS; a customer-managed KMS key adds
# audit/rotation control at ~$1/month plus API costs, which is overkill for this project.
resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Belt and braces: even if someone adds a public bucket policy or ACL by mistake, S3 refuses it.
resource "aws_s3_bucket_public_access_block" "state" {
  bucket = aws_s3_bucket.state.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Disable ACLs entirely ("bucket owner enforced"). Access is then controlled only by IAM and
# the bucket policy, which is AWS's recommended default for new buckets.
resource "aws_s3_bucket_ownership_controls" "state" {
  bucket = aws_s3_bucket.state.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# Old state versions pile up forever otherwise. Keep 90 days of history, which is plenty to
# recover from a mistake, and clean up failed multipart uploads.
resource "aws_s3_bucket_lifecycle_configuration" "state" {
  bucket = aws_s3_bucket.state.id

  rule {
    id     = "expire-old-state-versions"
    status = "Enabled"

    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 90
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }

  # Lifecycle rules on a bucket require versioning to be configured first.
  depends_on = [aws_s3_bucket_versioning.state]
}

# Refuse any request that isn't over HTTPS, so state never crosses the network in plaintext.
# A "Deny" in a bucket policy wins over any "Allow" elsewhere.
data "aws_iam_policy_document" "state" {
  statement {
    sid     = "DenyInsecureTransport"
    effect  = "Deny"
    actions = ["s3:*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    resources = [
      aws_s3_bucket.state.arn,
      "${aws_s3_bucket.state.arn}/*",
    ]

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "state" {
  bucket = aws_s3_bucket.state.id
  policy = data.aws_iam_policy_document.state.json

  # S3 rejects some policies while the public access block is still being applied.
  depends_on = [aws_s3_bucket_public_access_block.state]
}
