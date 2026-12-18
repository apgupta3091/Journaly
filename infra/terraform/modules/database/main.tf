# RDS Postgres for the API. One small single-AZ instance in the private subnets: unreachable
# from the internet, and reachable inside the VPC only from the security groups we allow.

resource "aws_db_subnet_group" "this" {
  name = var.name
  # RDS requires subnets in at least 2 AZs even for a single-AZ instance, so it has somewhere
  # to fail over to if you later flip multi_az on.
  subnet_ids = var.subnet_ids

  tags = { Name = var.name }
}

resource "aws_security_group" "this" {
  name        = "${var.name}-db"
  description = "Postgres: inbound 5432 only from allowed security groups"
  vpc_id      = var.vpc_id

  tags = { Name = "${var.name}-db" }
}

# Allow by security group, not by IP range: "anything wearing the API task's SG may connect"
# keeps working as tasks come and go with new IPs, and nothing else in the VPC gets in.
# No egress rules: the database never starts connections of its own.
resource "aws_vpc_security_group_ingress_rule" "postgres" {
  for_each = toset(var.allowed_security_group_ids)

  security_group_id            = aws_security_group.this.id
  referenced_security_group_id = each.value
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  description                  = "Postgres from ${each.value}"
}

resource "aws_db_instance" "this" {
  identifier = var.name

  engine = "postgres"
  # Major version only: AWS picks the current 17.x minor and applies minor (patch) upgrades
  # in the maintenance window. Major upgrades are always a deliberate change here.
  engine_version             = "17"
  auto_minor_version_upgrade = true

  # db.t4g.micro (2 vCPU burstable, 1 GiB, Graviton) is the cheapest current instance,
  # ~$12/month. Plenty for one user's journal; resize later without losing data.
  instance_class        = var.instance_class
  allocated_storage     = var.allocated_storage_gb
  max_allocated_storage = var.max_allocated_storage_gb # storage autoscaling ceiling
  storage_type          = "gp3"
  storage_encrypted     = true # free (AWS-managed key); journal entries are personal data

  db_name  = var.db_name
  username = var.master_username
  # RDS generates the password and stores it in Secrets Manager (and rotates it, every 7 days
  # by default). It never appears in Terraform code, plan output, or state, unlike a
  # `password = ...` argument, which would sit in plain text in the state file.
  manage_master_user_password = true

  db_subnet_group_name   = aws_db_subnet_group.this.name
  vpc_security_group_ids = [aws_security_group.this.id]
  publicly_accessible    = false

  # Single-AZ halves the cost. Multi-AZ keeps a standby in another AZ for automatic failover;
  # turn it on for prod, where a ~minutes-long AZ outage matters.
  multi_az = var.multi_az

  backup_retention_period = var.backup_retention_days
  copy_tags_to_snapshot   = true
  deletion_protection     = var.deletion_protection
  # Take a final snapshot on destroy unless told not to (dev is disposable; prod is not).
  skip_final_snapshot       = var.skip_final_snapshot
  final_snapshot_identifier = var.skip_final_snapshot ? null : "${var.name}-final"
  # Dev: apply changes now instead of waiting for the weekly maintenance window.
  apply_immediately = var.apply_immediately

  tags = { Name = var.name }
}
