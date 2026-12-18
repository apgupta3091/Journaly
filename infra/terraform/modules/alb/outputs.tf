output "dns_name" {
  description = "Public DNS name of the ALB (point your domain's alias record here)."
  value       = aws_lb.this.dns_name
}

output "zone_id" {
  description = "Hosted zone ID of the ALB, needed for Route 53 alias records."
  value       = aws_lb.this.zone_id
}

output "security_group_id" {
  description = "The ALB's security group; targets allow inbound from it."
  value       = aws_security_group.this.id
}

output "target_group_arn" {
  description = "Target group the ECS service registers tasks into."
  value       = aws_lb_target_group.this.arn
  # ECS refuses to attach a target group that no listener uses yet, so make anything that
  # reads this output wait for the listener too.
  depends_on = [aws_lb_listener.http]
}
