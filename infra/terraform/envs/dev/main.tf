locals {
  # One naming scheme everywhere: <project>-<env>, e.g. "journaly-dev".
  name = "${var.project}-${var.env}"
}

module "network" {
  source = "../../modules/network"

  name       = local.name
  cidr_block = "10.0.0.0/16"
  az_count   = 2

  enable_nat_gateway = var.enable_nat_gateway
  # Dev doesn't need to survive an AZ outage, so one shared NAT (when enabled) is plenty.
  single_nat_gateway = true
}

module "ecr" {
  source = "../../modules/ecr"

  name = local.name
  # Dev is disposable: let `terraform destroy` remove the repo even if images remain.
  force_delete = true
}

# ---------------------------------------------------------------------------------------------
# Compute (PR 9): ALB -> ECS Fargate tasks -> RDS Postgres
# ---------------------------------------------------------------------------------------------
locals {
  # Where tasks run. With NAT: private subnets, no public IP (the textbook setup). Without
  # NAT (the free dev default): public subnets with a public IP, so tasks can reach ECR,
  # CloudWatch, and Secrets Manager. The task security group still only admits the ALB, so
  # the public IP doesn't make the container reachable from the internet. RDS stays private
  # either way.
  task_subnet_ids = var.enable_nat_gateway ? module.network.private_subnet_ids : module.network.public_subnet_ids

  # Config the app reads (JOURNALY_ prefix, see backend/app/core/config.py). Empty
  # placeholders are dropped, so a missing value fails app start-up loudly instead of
  # arriving as "".
  api_environment = {
    for k, v in {
      JOURNALY_ENVIRONMENT = var.env
      JOURNALY_LOG_LEVEL   = "INFO"
      JOURNALY_AWS_REGION  = var.region
      # Database location. The credentials come from Secrets Manager (below), and the app
      # builds its URL from all of these parts (see infra/README.md).
      JOURNALY_DB_HOST = module.database.address
      JOURNALY_DB_PORT = tostring(module.database.port)
      JOURNALY_DB_NAME = module.database.db_name
      # Placeholders until PR 11 creates the bucket and the Cognito user pool.
      JOURNALY_AUDIO_BUCKET          = var.audio_bucket_name
      JOURNALY_COGNITO_USER_POOL_ID  = var.cognito_user_pool_id
      JOURNALY_COGNITO_APP_CLIENT_ID = var.cognito_app_client_id
    } : k => v if v != null && v != ""
  }
}

module "alb" {
  source = "../../modules/alb"

  name              = local.name
  vpc_id            = module.network.vpc_id
  vpc_cidr_block    = module.network.vpc_cidr_block
  public_subnet_ids = module.network.public_subnet_ids
  # null until you set domain_name (see https.tf): the ALB then serves plain HTTP only.
  enable_https    = local.https_enabled
  certificate_arn = local.https_enabled ? aws_acm_certificate_validation.api[0].certificate_arn : null
}

module "api" {
  source = "../../modules/ecs_service"

  name   = "${local.name}-api"
  image  = "${module.ecr.repository_url}:${var.api_image_tag}"
  cpu    = var.api_cpu
  memory = var.api_memory
  # 0 by default: there's no image in ECR on the first apply, and the app can't start until
  # PR 11 provides the audio bucket and Cognito pool. Raise it once those exist.
  desired_count = var.api_desired_count

  vpc_id                = module.network.vpc_id
  subnet_ids            = local.task_subnet_ids
  assign_public_ip      = !var.enable_nat_gateway
  alb_security_group_id = module.alb.security_group_id
  target_group_arn      = module.alb.target_group_arn

  environment = local.api_environment
  secrets = {
    JOURNALY_DB_USER     = { secret_arn = module.database.master_user_secret_arn, json_key = "username" }
    JOURNALY_DB_PASSWORD = { secret_arn = module.database.master_user_secret_arn, json_key = "password" }
  }

  log_retention_days = 14
}

module "database" {
  source = "../../modules/database"

  name                       = local.name
  vpc_id                     = module.network.vpc_id
  subnet_ids                 = module.network.private_subnet_ids
  allowed_security_group_ids = { api = module.api.security_group_id }
  instance_class             = var.db_instance_class

  # Dev is disposable: allow `terraform destroy` without a final snapshot. Flip all three
  # for prod.
  deletion_protection = false
  skip_final_snapshot = true
  apply_immediately   = true
}
