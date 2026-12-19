output "user_pool_id" {
  description = "User pool ID, e.g. us-east-1_AbC123 (JOURNALY_COGNITO_USER_POOL_ID)."
  value       = aws_cognito_user_pool.this.id
}

output "user_pool_arn" {
  description = "ARN of the user pool, for IAM policies."
  value       = aws_cognito_user_pool.this.arn
}

output "app_client_id" {
  description = "Public client ID for the mobile app (JOURNALY_COGNITO_APP_CLIENT_ID). Not a secret."
  value       = aws_cognito_user_pool_client.mobile.id
}

output "issuer" {
  description = "The `iss` claim in this pool's tokens. The backend derives the same URL from the pool ID."
  value       = "https://${aws_cognito_user_pool.this.endpoint}"
}

output "jwks_url" {
  description = "Public signing keys the API uses to verify tokens."
  value       = "https://${aws_cognito_user_pool.this.endpoint}/.well-known/jwks.json"
}
