# Optional HTTPS. An ACM certificate is free, but AWS only issues one for a domain you can
# prove you control, here by creating a DNS record in your Route 53 hosted zone. With no
# domain (domain_name = null) none of this is created and the ALB serves plain HTTP, which is
# fine for a first apply and a /health smoke test but NOT for real use: bearer tokens and
# journal audio must never cross the internet unencrypted.

locals {
  https_enabled = var.domain_name != null
}

resource "aws_acm_certificate" "api" {
  count = local.https_enabled ? 1 : 0

  domain_name       = var.domain_name
  validation_method = "DNS"

  # Replacing a cert in use by a listener: create the new one first, then delete the old.
  lifecycle {
    create_before_destroy = true
  }
}

# ACM asks for a specific CNAME record to prove ownership; create it for ACM.
resource "aws_route53_record" "api_cert_validation" {
  for_each = local.https_enabled ? {
    for o in aws_acm_certificate.api[0].domain_validation_options : o.domain_name => o
  } : {}

  zone_id         = var.route53_zone_id
  name            = each.value.resource_record_name
  type            = each.value.resource_record_type
  records         = [each.value.resource_record_value]
  ttl             = 300
  allow_overwrite = true
}

# Waits until ACM sees the record and issues the cert (usually a few minutes).
resource "aws_acm_certificate_validation" "api" {
  count = local.https_enabled ? 1 : 0

  certificate_arn         = aws_acm_certificate.api[0].arn
  validation_record_fqdns = [for r in aws_route53_record.api_cert_validation : r.fqdn]
}

# api.example.com -> the ALB. An alias record is Route 53's free, AWS-aware CNAME that follows
# the ALB's changing IPs.
resource "aws_route53_record" "api" {
  count = local.https_enabled ? 1 : 0

  zone_id = var.route53_zone_id
  name    = var.domain_name
  type    = "A"

  alias {
    name                   = module.alb.dns_name
    zone_id                = module.alb.zone_id
    evaluate_target_health = true
  }
}
