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
