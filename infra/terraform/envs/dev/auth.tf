# ---------------------------------------------------------------------------------------------
# Sign-in (PR 11): Cognito user pool + the mobile app's public client
# ---------------------------------------------------------------------------------------------
# The app signs users in against this pool and sends the access token to the API, which
# verifies it (JOURNALY_COGNITO_USER_POOL_ID / _APP_CLIENT_ID in main.tf).

module "cognito" {
  source = "../../modules/cognito"

  name = local.name
  # Dev is disposable: let `terraform destroy` remove the pool (and its test users).
  deletion_protection = false
}
