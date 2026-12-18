# A VPC written by hand rather than with the popular terraform-aws-modules/vpc module. That
# module is great in production, but it hides ~20 resources behind a few inputs; writing them
# out once shows how the pieces fit: VPC -> subnets -> route tables -> gateways.
#
# Layout (az_count = 2, default CIDR):
#   public  subnets 10.0.0.0/24, 10.0.1.0/24     -> route 0.0.0.0/0 to the Internet Gateway.
#                                                  For things the internet must reach (the ALB)
#                                                  and NAT gateways.
#   private subnets 10.0.100.0/24, 10.0.101.0/24 -> no inbound route from the internet. For RDS,
#                                                  ECS tasks, and Lambdas. Outbound internet only
#                                                  if NAT is enabled.

# Ask AWS which AZs this region has, instead of hardcoding "us-east-1a"/"us-east-1b".
data "aws_availability_zones" "available" {
  state = "available"
}

locals {
  azs = slice(data.aws_availability_zones.available.names, 0, var.az_count)

  # How many NAT gateways to create: none, one shared one, or one per AZ.
  nat_gateway_count = var.enable_nat_gateway ? (var.single_nat_gateway ? 1 : var.az_count) : 0
}

resource "aws_vpc" "this" {
  cidr_block = var.cidr_block

  # Both are needed for private DNS names (e.g. the RDS endpoint, VPC endpoints) to resolve
  # inside the VPC.
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = var.name }
}

# Lock down the VPC's default security group (it allows all traffic between members by
# default). Taking it over with no rules means nothing can accidentally rely on it; every
# service gets its own explicit security group in later PRs. This is a CIS benchmark item.
resource "aws_default_security_group" "this" {
  vpc_id = aws_vpc.this.id

  tags = { Name = "${var.name}-default-do-not-use" }
}

# ---------------------------------------------------------------------------------------------
# Public subnets
# ---------------------------------------------------------------------------------------------
resource "aws_internet_gateway" "this" {
  vpc_id = aws_vpc.this.id

  tags = { Name = var.name }
}

resource "aws_subnet" "public" {
  count = var.az_count

  vpc_id            = aws_vpc.this.id
  availability_zone = local.azs[count.index]
  # cidrsubnet("10.0.0.0/16", 8, n) carves out the n-th /24 (10.0.n.0/24).
  cidr_block = cidrsubnet(var.cidr_block, 8, count.index)

  # Deliberately false: nothing gets a public IP just by launching here. Resources that need
  # one (the ALB, NAT gateways) get it explicitly.
  map_public_ip_on_launch = false

  tags = {
    Name = "${var.name}-public-${local.azs[count.index]}"
    Tier = "public"
  }
}

# One route table shared by all public subnets: local VPC traffic stays local (implicit
# route), everything else goes out through the Internet Gateway.
resource "aws_route_table" "public" {
  vpc_id = aws_vpc.this.id

  tags = { Name = "${var.name}-public" }
}

resource "aws_route" "public_internet" {
  route_table_id         = aws_route_table.public.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.this.id
}

resource "aws_route_table_association" "public" {
  count = var.az_count

  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

# ---------------------------------------------------------------------------------------------
# Private subnets
# ---------------------------------------------------------------------------------------------
resource "aws_subnet" "private" {
  count = var.az_count

  vpc_id            = aws_vpc.this.id
  availability_zone = local.azs[count.index]
  # Offset by 100 so private ranges are easy to spot: 10.0.100.0/24, 10.0.101.0/24, ...
  cidr_block = cidrsubnet(var.cidr_block, 8, count.index + 100)

  tags = {
    Name = "${var.name}-private-${local.azs[count.index]}"
    Tier = "private"
  }
}

# One route table PER private subnet, because with per-AZ NAT each AZ routes to its own NAT
# gateway (so an AZ outage doesn't cut off the others). Without NAT these tables only have the
# implicit local route plus the S3 endpoint route below.
resource "aws_route_table" "private" {
  count = var.az_count

  vpc_id = aws_vpc.this.id

  tags = { Name = "${var.name}-private-${local.azs[count.index]}" }
}

resource "aws_route_table_association" "private" {
  count = var.az_count

  subnet_id      = aws_subnet.private[count.index].id
  route_table_id = aws_route_table.private[count.index].id
}

# ---------------------------------------------------------------------------------------------
# NAT gateways (optional, the main cost lever in this module)
# ---------------------------------------------------------------------------------------------
# A NAT gateway lets private resources make OUTBOUND connections (pull images, call Bedrock,
# reach Cognito's public keys) while staying unreachable from the internet. It lives in a public
# subnet and needs a static public IP (Elastic IP).
resource "aws_eip" "nat" {
  count = local.nat_gateway_count

  domain = "vpc"

  tags = { Name = "${var.name}-nat-${local.azs[count.index]}" }

  depends_on = [aws_internet_gateway.this]
}

resource "aws_nat_gateway" "this" {
  count = local.nat_gateway_count

  allocation_id = aws_eip.nat[count.index].id
  subnet_id     = aws_subnet.public[count.index].id

  tags = { Name = "${var.name}-${local.azs[count.index]}" }

  depends_on = [aws_internet_gateway.this]
}

resource "aws_route" "private_nat" {
  count = local.nat_gateway_count > 0 ? var.az_count : 0

  route_table_id         = aws_route_table.private[count.index].id
  destination_cidr_block = "0.0.0.0/0"
  # Single NAT: every AZ uses gateway 0. Per-AZ NAT: each AZ uses its own.
  nat_gateway_id = aws_nat_gateway.this[var.single_nat_gateway ? 0 : count.index].id
}

# ---------------------------------------------------------------------------------------------
# VPC endpoints
# ---------------------------------------------------------------------------------------------
# A *gateway* endpoint for S3 is free. It adds a route so traffic from private subnets to S3
# (audio uploads, and the image layers ECR stores in S3) stays on the AWS network instead of
# going through a NAT gateway, which would bill $0.045/GB for it.
#
# Other services (ECR API, CloudWatch Logs, Bedrock, ...) only offer *interface* endpoints,
# which cost ~$7/month per AZ each. Whether to use those or a NAT gateway is decided in PR 9
# alongside ECS, when we know exactly which services the tasks need.
resource "aws_vpc_endpoint" "s3" {
  vpc_id            = aws_vpc.this.id
  service_name      = "com.amazonaws.${data.aws_region.current.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = aws_route_table.private[*].id

  tags = { Name = "${var.name}-s3" }
}

data "aws_region" "current" {}
