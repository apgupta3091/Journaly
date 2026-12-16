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
