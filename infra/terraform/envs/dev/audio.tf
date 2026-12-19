# ---------------------------------------------------------------------------------------------
# Audio storage (PR 11): the private bucket the phone uploads recordings to
# ---------------------------------------------------------------------------------------------
module "audio_bucket" {
  source = "../../modules/audio_bucket"

  name                 = local.name
  cors_allowed_origins = var.audio_cors_allowed_origins
  # Dev is disposable: let `terraform destroy` delete the bucket even with audio in it.
  force_destroy = true
}

locals {
  # Every key the backend writes looks like audio/<user_id>/<entry_id>.<ext>
  # (_audio_key in backend/app/services/entries.py), so the app only gets this prefix.
  audio_objects_arn = "${module.audio_bucket.bucket_arn}/audio/*"
}

# Least privilege for the API's task role: exactly the S3 calls in
# backend/app/storage/audio.py, on exactly our bucket.
data "aws_iam_policy_document" "api_audio" {
  statement {
    sid = "AudioObjects"
    actions = [
      # A presigned URL carries the signer's permissions: S3 accepts the phone's PUT only if
      # the role that signed it may PutObject. So the API needs PutObject even though it
      # never uploads bytes itself.
      "s3:PutObject",
      # head_object (the "did the upload arrive?" check) is authorized as GetObject.
      "s3:GetObject",
      "s3:DeleteObject",
    ]
    resources = [local.audio_objects_arn]
  }

  # Without ListBucket, S3 answers a HEAD for a missing key with 403 instead of 404 (so it
  # doesn't leak which keys exist). The app relies on 404 to mean "not uploaded yet". This
  # only reveals key names (opaque UUIDs), never audio. No prefix condition: HEAD requests
  # carry no s3:prefix, so a condition would bring the 403s back.
  statement {
    sid       = "ListForNotFound"
    actions   = ["s3:ListBucket"]
    resources = [module.audio_bucket.bucket_arn]
  }
}

resource "aws_iam_role_policy" "api_audio" {
  name   = "audio-bucket"
  role   = module.api.task_role_name
  policy = data.aws_iam_policy_document.api_audio.json
}
