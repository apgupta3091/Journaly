# Application Load Balancer: the API's single public entry point. It lives in the public
# subnets, terminates HTTPS, and forwards requests to whichever healthy ECS tasks are running.
# Tasks come and go (deploys, crashes); the ALB's DNS name stays the same.

locals {
  # A plain bool, not "certificate_arn != null": a freshly created certificate's ARN is
  # unknown at plan time, and count can't depend on an unknown value.
  https_enabled = var.enable_https
}

resource "aws_security_group" "this" {
  name        = "${var.name}-alb"
  description = "ALB: HTTP/HTTPS from the internet, forwards to targets in the VPC"
  vpc_id      = var.vpc_id

  tags = { Name = "${var.name}-alb" }
}

# Port 80 stays open even with HTTPS: it only answers with a redirect to 443.
resource "aws_vpc_security_group_ingress_rule" "http" {
  security_group_id = aws_security_group.this.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  description       = "HTTP from anywhere"
}

resource "aws_vpc_security_group_ingress_rule" "https" {
  count = local.https_enabled ? 1 : 0

  security_group_id = aws_security_group.this.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  description       = "HTTPS from anywhere"
}

# The ALB only ever talks to its targets (requests and health checks) on the app port.
resource "aws_vpc_security_group_egress_rule" "targets" {
  security_group_id = aws_security_group.this.id
  cidr_ipv4         = var.vpc_cidr_block
  ip_protocol       = "tcp"
  from_port         = var.target_port
  to_port           = var.target_port
  description       = "To targets on the app port"
}

resource "aws_lb" "this" {
  name               = var.name
  load_balancer_type = "application"
  internal           = false
  subnets            = var.public_subnet_ids
  security_groups    = [aws_security_group.this.id]

  # Drop requests with malformed headers instead of passing them on (request-smuggling defence).
  drop_invalid_header_fields = true
  enable_deletion_protection = var.deletion_protection

  tags = { Name = var.name }
}

# A target group is the list of backends plus how to health-check them. target_type "ip"
# is required for Fargate: each task gets its own network interface and IP (awsvpc mode).
resource "aws_lb_target_group" "this" {
  name        = var.name
  vpc_id      = var.vpc_id
  target_type = "ip"
  port        = var.target_port
  protocol    = "HTTP" # plain HTTP inside the VPC; TLS ends at the ALB

  # How long to let in-flight requests finish before a stopping task is removed. The default
  # (300s) makes every deploy wait 5 minutes; API requests here take well under 30s.
  deregistration_delay = 30

  # /health never touches the DB, so a DB blip doesn't make the ALB kill every task.
  health_check {
    path                = var.health_check_path
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = { Name = var.name }
}

# With a certificate: HTTP redirects to HTTPS. Without one (a first apply, before you own a
# domain): HTTP forwards straight to the app so you can smoke-test it. Don't send real
# tokens or journal audio over that plain-HTTP setup.
resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.this.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type             = local.https_enabled ? "redirect" : "forward"
    target_group_arn = local.https_enabled ? null : aws_lb_target_group.this.arn

    dynamic "redirect" {
      for_each = local.https_enabled ? [1] : []
      content {
        protocol    = "HTTPS"
        port        = "443"
        status_code = "HTTP_301"
      }
    }
  }
}

resource "aws_lb_listener" "https" {
  count = local.https_enabled ? 1 : 0

  load_balancer_arn = aws_lb.this.arn
  port              = 443
  protocol          = "HTTPS"
  certificate_arn   = var.certificate_arn
  # AWS's recommended policy: TLS 1.3, with TLS 1.2 for older clients, no weak ciphers.
  ssl_policy = "ELBSecurityPolicy-TLS13-1-2-2021-06"

  lifecycle {
    precondition {
      condition     = var.certificate_arn != null
      error_message = "enable_https is true but certificate_arn is not set."
    }
  }

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.this.arn
  }
}
