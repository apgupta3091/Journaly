output "vpc_id" {
  description = "ID of the VPC."
  value       = aws_vpc.this.id
}

output "vpc_cidr_block" {
  description = "CIDR range of the VPC, handy for security group rules."
  value       = aws_vpc.this.cidr_block
}

output "azs" {
  description = "Availability Zones the subnets were placed in, in subnet order."
  value       = local.azs
}

output "public_subnet_ids" {
  description = "Public subnet IDs (for the ALB)."
  value       = aws_subnet.public[*].id
}

output "private_subnet_ids" {
  description = "Private subnet IDs (for RDS, ECS tasks, Lambdas)."
  value       = aws_subnet.private[*].id
}

output "private_route_table_ids" {
  description = "Private route table IDs, for attaching more gateway endpoints later."
  value       = aws_route_table.private[*].id
}

output "nat_gateway_public_ips" {
  description = "Public IPs that private-subnet traffic appears to come from (empty when NAT is disabled)."
  value       = aws_eip.nat[*].public_ip
}
