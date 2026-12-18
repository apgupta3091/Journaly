# ECS on Fargate: AWS runs our container without us managing servers. The pieces:
#   cluster          -> a namespace for services (free on its own)
#   task definition  -> "how to run one copy": image, CPU/memory, env vars, secrets, logs
#   service          -> "keep N copies running", replace failed ones, register them in the ALB

data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

locals {
  # Distinct secret ARNs, for the IAM policy (one secret can feed several env vars).
  secret_arns = distinct([for s in values(var.secrets) : s.secret_arn])
  # Decide "create the policy?" from the map's keys, which are known at plan time. Counting
  # secret_arns instead fails on the first plan: the ARNs don't exist until apply.
  has_secrets = length(var.secrets) > 0
}

resource "aws_ecs_cluster" "this" {
  name = var.name

  # Container Insights adds per-task CPU/memory metrics but bills them as custom CloudWatch
  # metrics. Basic service-level metrics are free, which is enough for dev.
  setting {
    name  = "containerInsights"
    value = var.container_insights ? "enabled" : "disabled"
  }
}

# Without a retention period, CloudWatch keeps (and bills) logs forever.
resource "aws_cloudwatch_log_group" "this" {
  name              = "/ecs/${var.name}"
  retention_in_days = var.log_retention_days
}

# ---------------------------------------------------------------------------------------------
# IAM: two roles with different jobs
# ---------------------------------------------------------------------------------------------
# Execution role: used by the ECS *agent* BEFORE your code starts, to pull the image, create
#   the log stream, and read the secrets it injects as env vars.
# Task role: the identity of *your code* while it runs (boto3 picks it up automatically).
#   This is what grants S3/Bedrock/Transcribe access in later PRs.
# Keeping them separate means the app can't read every secret the agent can, and the agent
# doesn't get the app's data permissions: each role has only what its job needs.

data "aws_iam_policy_document" "ecs_tasks_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
    # Only ECS acting for THIS account may assume the role ("confused deputy" protection).
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_iam_role" "execution" {
  name               = "${var.name}-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

# AWS-managed policy: ECR pull + CloudWatch Logs writes. The standard choice for this role.
resource "aws_iam_role_policy_attachment" "execution" {
  role       = aws_iam_role.execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

# Read exactly the secrets this task injects, nothing else.
data "aws_iam_policy_document" "read_secrets" {
  count = local.has_secrets ? 1 : 0

  statement {
    actions   = ["secretsmanager:GetSecretValue"]
    resources = local.secret_arns
  }
}

resource "aws_iam_role_policy" "execution_secrets" {
  count = local.has_secrets ? 1 : 0

  name   = "read-injected-secrets"
  role   = aws_iam_role.execution.id
  policy = data.aws_iam_policy_document.read_secrets[0].json
}

# No permissions yet: the app's S3/Bedrock policies are attached to this role (via the
# task_role_name output) by the PRs that create those resources.
resource "aws_iam_role" "task" {
  name               = "${var.name}-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_assume.json
}

# ---------------------------------------------------------------------------------------------
# Networking
# ---------------------------------------------------------------------------------------------
resource "aws_security_group" "this" {
  name        = "${var.name}-tasks"
  description = "API tasks: inbound only from the ALB on the app port"
  vpc_id      = var.vpc_id

  tags = { Name = "${var.name}-tasks" }
}

resource "aws_vpc_security_group_ingress_rule" "from_alb" {
  security_group_id            = aws_security_group.this.id
  referenced_security_group_id = var.alb_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = var.container_port
  to_port                      = var.container_port
  description                  = "App port from the ALB only"
}

# Outbound is open: tasks call many AWS APIs (ECR, Logs, Secrets Manager, Cognito, Bedrock)
# whose IPs change constantly, plus RDS. Inbound is where the real protection is: nothing
# but the ALB can reach the container, even if it has a public IP.
resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.this.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
  description       = "All outbound"
}

# ---------------------------------------------------------------------------------------------
# Task definition and service
# ---------------------------------------------------------------------------------------------
resource "aws_ecs_task_definition" "this" {
  family                   = var.name
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc" # the only mode Fargate supports: one ENI + IP per task
  cpu                      = var.cpu
  memory                   = var.memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    # Must match the image's architecture. CI builds on x86 runners today; ARM64 (Graviton)
    # is ~20% cheaper per vCPU-hour if we ever build arm64 images.
    cpu_architecture = var.cpu_architecture
  }

  container_definitions = jsonencode([
    {
      name      = "api"
      image     = var.image
      essential = true

      portMappings = [{ containerPort = var.container_port, protocol = "tcp" }]

      # Plain config is visible in the console and in Terraform state. Anything secret goes
      # in `secrets` instead: ECS fetches it at start-up, so the value never appears in the
      # task definition.
      environment = [for k, v in var.environment : { name = k, value = v }]
      secrets = [
        for k, s in var.secrets : {
          name = k
          # "<arn>:<json-key>::" picks one field out of a JSON secret (e.g. RDS's password).
          valueFrom = s.json_key == null ? s.secret_arn : "${s.secret_arn}:${s.json_key}::"
        }
      ]

      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.this.name
          awslogs-region        = data.aws_region.current.region
          awslogs-stream-prefix = "api"
        }
      }
    }
  ])
}

resource "aws_ecs_service" "this" {
  name            = var.name
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.this.arn
  launch_type     = "FARGATE"
  desired_count   = var.desired_count

  network_configuration {
    subnets          = var.subnet_ids
    security_groups  = [aws_security_group.this.id]
    assign_public_ip = var.assign_public_ip
  }

  load_balancer {
    target_group_arn = var.target_group_arn
    container_name   = "api"
    container_port   = var.container_port
  }

  # Give a new task time to boot before ALB health checks can mark it unhealthy.
  health_check_grace_period_seconds = 30

  # If a deploy's new tasks keep failing, stop and roll back to the last working task
  # definition instead of crash-looping forever.
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
}
