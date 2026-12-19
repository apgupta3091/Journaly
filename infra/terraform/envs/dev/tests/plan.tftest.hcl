# Plan-only smoke test with a mocked AWS provider: no credentials, no network, no cost.
# `terraform validate` only checks syntax; this catches plan-time errors such as a count or
# for_each that depends on an ID AWS hasn't created yet. Run: terraform init -backend=false
# && terraform test (from infra/terraform/envs/dev).
mock_provider "aws" {
  mock_data "aws_availability_zones" { defaults = { names = ["us-east-1a", "us-east-1b"] } }
  mock_data "aws_caller_identity" { defaults = { account_id = "123456789012" } }
  mock_data "aws_region" { defaults = { region = "us-east-1", name = "us-east-1" } }
  mock_data "aws_iam_policy_document" { defaults = { json = "{}" } }
}
run "plan_http_only" {
  command = plan

  # The bucket ARN is only known after apply. Give it a value so the task role's IAM policy,
  # which is built from it, can be checked at plan time.
  override_resource {
    override_during = plan
    target          = module.audio_bucket.aws_s3_bucket.this
    values          = { id = "journaly-dev-audio-123456789012-us-east-1", arn = "arn:aws:s3:::journaly-dev-audio-123456789012-us-east-1" }
  }

  # --- Task role: only the audio/ prefix of our bucket ---
  assert {
    condition     = toset(data.aws_iam_policy_document.api_audio.statement[0].resources) == toset(["arn:aws:s3:::journaly-dev-audio-123456789012-us-east-1/audio/*"])
    error_message = "The task role's object permissions must be scoped to the audio/ prefix."
  }
  assert {
    condition     = toset(data.aws_iam_policy_document.api_audio.statement[0].actions) == toset(["s3:PutObject", "s3:GetObject", "s3:DeleteObject"])
    error_message = "The task role must get only the object actions storage/audio.py uses."
  }
}
run "plan_https" {
  command = plan
  variables {
    domain_name     = "api.example.com"
    route53_zone_id = "Z123"
  }
  # The real provider fills domain_validation_options at plan time; the mock can't.
  override_resource {
    override_during = plan
    target          = aws_acm_certificate.api[0]
    values          = { arn = "arn:aws:acm:us-east-1:123456789012:certificate/abc", domain_validation_options = [{ domain_name = "api.example.com", resource_record_name = "_x.api.example.com", resource_record_type = "CNAME", resource_record_value = "_y.acm" }] }
  }
}

# A root module's tests can only see a child module's outputs, so the modules' own settings
# are checked by planning each module directly (same mocked provider, still no AWS).
run "audio_bucket_module" {
  command = plan
  module {
    source = "../../modules/audio_bucket"
  }
  variables {
    name                 = "journaly-test"
    cors_allowed_origins = ["http://localhost:8081"]
  }
  override_resource {
    override_during = plan
    target          = aws_s3_bucket.this
    values          = { id = "journaly-test-audio-123456789012-us-east-1", arn = "arn:aws:s3:::journaly-test-audio-123456789012-us-east-1" }
  }

  # --- Audio bucket: private, encrypted, TLS-only, and audio is never auto-expired ---
  assert {
    condition = alltrue([
      aws_s3_bucket_public_access_block.this.block_public_acls,
      aws_s3_bucket_public_access_block.this.block_public_policy,
      aws_s3_bucket_public_access_block.this.ignore_public_acls,
      aws_s3_bucket_public_access_block.this.restrict_public_buckets,
    ])
    error_message = "The audio bucket must block all public access."
  }
  assert {
    condition     = one(aws_s3_bucket_ownership_controls.this.rule).object_ownership == "BucketOwnerEnforced"
    error_message = "ACLs must be disabled (BucketOwnerEnforced)."
  }
  assert {
    condition     = one(one(aws_s3_bucket_server_side_encryption_configuration.this.rule).apply_server_side_encryption_by_default).sse_algorithm == "AES256"
    error_message = "Audio must be encrypted at rest."
  }
  assert {
    condition     = one(data.aws_iam_policy_document.tls_only.statement).effect == "Deny" && one(one(data.aws_iam_policy_document.tls_only.statement).condition).variable == "aws:SecureTransport"
    error_message = "The bucket policy must deny non-TLS requests."
  }
  # Only these two rules: a rule that expires current objects would delete users' journals.
  assert {
    condition     = [for r in aws_s3_bucket_lifecycle_configuration.this.rule : r.id] == ["abort-incomplete-multipart-uploads", "expire-noncurrent-versions"]
    error_message = "Unexpected lifecycle rules; current audio must never be auto-expired."
  }
  assert {
    condition     = one(aws_s3_bucket_lifecycle_configuration.this.rule[0].abort_incomplete_multipart_upload).days_after_initiation == 1
    error_message = "Incomplete multipart uploads must be cleaned up."
  }
  assert {
    condition     = aws_s3_bucket_versioning.this.versioning_configuration[0].status == "Enabled"
    error_message = "Versioning must be on (short undo window for overwrites/deletes)."
  }
  assert {
    condition     = one(aws_s3_bucket_cors_configuration.this[0].cors_rule).allowed_methods == toset(["PUT"])
    error_message = "CORS must allow only PUT (presigned uploads)."
  }
}

run "cognito_module" {
  command = plan
  module {
    source = "../../modules/cognito"
  }
  variables {
    name = "journaly-test"
  }

  # --- Cognito: public client, no secret, SRP sign-in ---
  assert {
    condition     = aws_cognito_user_pool_client.mobile.generate_secret == false
    error_message = "The mobile app client must not have a secret."
  }
  assert {
    condition     = !contains(aws_cognito_user_pool_client.mobile.explicit_auth_flows, "ALLOW_USER_PASSWORD_AUTH")
    error_message = "Plain-password auth must stay off; the app uses SRP."
  }
  assert {
    condition     = aws_cognito_user_pool.this.username_attributes == toset(["email"])
    error_message = "Users sign in with their email."
  }
  assert {
    condition     = aws_cognito_user_pool.this.deletion_protection == "ACTIVE"
    error_message = "Deletion protection must default to on."
  }
}
