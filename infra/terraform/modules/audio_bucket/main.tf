# Private bucket for users' voice recordings. The phone PUTs audio straight here with a
# presigned URL from the API (backend/app/storage/audio.py), so nothing in this bucket is
# ever public: every read and write is either signed by our task role or not allowed.

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

resource "aws_s3_bucket" "this" {
  # Bucket names are global across all AWS customers; account ID + region make it unique
  # without hardcoding the account ID in git (same scheme as the state bucket).
  bucket = "${var.name}-audio-${data.aws_caller_identity.current.account_id}-${data.aws_region.current.region}"

  # true lets `terraform destroy` delete a bucket that still holds audio (and old versions).
  force_destroy = var.force_destroy
}

# Bucket owner enforced = ACLs are disabled. Access is decided only by IAM and the bucket
# policy, one place to look. AWS's default for new buckets, stated explicitly here.
resource "aws_s3_bucket_ownership_controls" "this" {
  bucket = aws_s3_bucket.this.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# Even a mistaken public policy or ACL is refused. Presigned URLs still work: they are signed
# requests made with our role's permissions, not public access.
resource "aws_s3_bucket_public_access_block" "this" {
  bucket = aws_s3_bucket.this.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# SSE-S3 (AES256): free, and needs no extra IAM permissions for the app or for presigned
# uploads. SSE-KMS would add a key policy we control and per-request CloudTrail logs of key
# use, at ~$1/month per key plus request charges (bucket keys reduce those). A reasonable
# upgrade for prod; not needed to keep the data encrypted at rest.
resource "aws_s3_bucket_server_side_encryption_configuration" "this" {
  bucket = aws_s3_bucket.this.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Versioning ON, with old versions expiring quickly (lifecycle below). Why:
# - A bug or a bad deploy that overwrites or deletes audio can be undone for a few days.
#   Keys are unique per entry, so normal use creates almost no extra versions.
# - But journal audio is personal data: when a user deletes it, it must really go away. So
#   a delete only leaves a short-lived "noncurrent" copy, not a permanent one.
resource "aws_s3_bucket_versioning" "this" {
  bucket = aws_s3_bucket.this.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "this" {
  bucket = aws_s3_bucket.this.id

  # Parts of an interrupted multipart upload are billed but invisible in the console.
  rule {
    id     = "abort-incomplete-multipart-uploads"
    status = "Enabled"
    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  # Permanently remove overwritten/deleted versions after a short recovery window, then the
  # leftover delete markers.
  rule {
    id     = "expire-noncurrent-versions"
    status = "Enabled"
    filter {}

    noncurrent_version_expiration {
      noncurrent_days = var.noncurrent_version_retention_days
    }

    expiration {
      expired_object_delete_marker = true
    }
  }

  # Deliberately NO expiration of current objects: the recordings are the user's journal.
  # Whether to drop audio after transcription is a product decision, not an infra default.

  # Lifecycle rules that act on versions need versioning configured first.
  depends_on = [aws_s3_bucket_versioning.this]
}

# Browsers only: a web page may PUT to a presigned URL from these origins. Native apps don't
# send an Origin header, so CORS doesn't apply to the Expo iOS/Android upload at all. CORS
# does not grant access either: the presigned signature is still what S3 checks.
resource "aws_s3_bucket_cors_configuration" "this" {
  count = length(var.cors_allowed_origins) > 0 ? 1 : 0

  bucket = aws_s3_bucket.this.id

  cors_rule {
    allowed_methods = ["PUT"]
    allowed_origins = var.cors_allowed_origins
    # Content-Type is part of the presigned signature, so the browser must be allowed to send it.
    allowed_headers = ["Content-Type"]
    expose_headers  = ["ETag"]
    max_age_seconds = 3000
  }
}

# Refuse any plain-HTTP request, so audio never crosses the network unencrypted. An explicit
# Deny in a bucket policy beats any Allow elsewhere.
data "aws_iam_policy_document" "tls_only" {
  statement {
    sid     = "DenyInsecureTransport"
    effect  = "Deny"
    actions = ["s3:*"]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    resources = [
      aws_s3_bucket.this.arn,
      "${aws_s3_bucket.this.arn}/*",
    ]

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "this" {
  bucket = aws_s3_bucket.this.id
  policy = data.aws_iam_policy_document.tls_only.json

  # S3 rejects some policies while the public access block is still being applied.
  depends_on = [aws_s3_bucket_public_access_block.this]
}
