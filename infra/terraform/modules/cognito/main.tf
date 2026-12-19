# Cognito user pool: AWS's managed user directory. It stores users and password hashes,
# sends verification emails, and issues signed JWTs. The mobile app signs in against it
# directly; our API never sees a password, it only verifies the access tokens Cognito signs
# (see backend/app/auth/).

resource "aws_cognito_user_pool" "this" {
  name = var.name

  # Users sign in with their email address instead of a separate username. Cognito still
  # gives each user an immutable `sub` (a UUID), which is what our users table keys on, so
  # a user can change their email later without becoming a different person.
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  # "Alice@x.com" and "alice@x.com" are the same person.
  username_configuration {
    case_sensitive = false
  }

  # Length matters far more than character classes (NIST SP 800-63B), so 12 characters with a
  # modest mix rather than a short password that must contain a symbol.
  password_policy {
    minimum_length                   = 12
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = false
    temporary_password_validity_days = 7
  }

  # "Forgot password" sends a code to the verified email. No SMS: it costs money per message
  # and needs an SNS setup.
  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }

  # Self sign-up from the app is allowed.
  admin_create_user_config {
    allow_admin_create_user_only = false
  }

  verification_message_template {
    default_email_option = "CONFIRM_WITH_CODE"
  }

  # Cognito's built-in email sender is free but capped at ~50 emails/day. Fine for dev; prod
  # should switch to SES (email_sending_account = "DEVELOPER").
  email_configuration {
    email_sending_account = "COGNITO_DEFAULT"
  }

  # MFA off for now; turning on TOTP ("OPTIONAL") later is a non-destructive change.
  mfa_configuration = "OFF"

  # ACTIVE makes AWS refuse to delete the pool (and every user in it) until it's switched
  # off. Off in dev so `terraform destroy` works; on for anything with real users.
  deletion_protection = var.deletion_protection ? "ACTIVE" : "INACTIVE"
}

# The app client is how a specific app talks to the pool. The mobile app is a *public*
# client: anything shipped inside an app binary can be extracted, so a client secret there
# would not be secret at all. Public clients have no secret and rely on the user's password
# (and later, PKCE for hosted sign-in) instead.
resource "aws_cognito_user_pool_client" "mobile" {
  name         = "${var.name}-mobile"
  user_pool_id = aws_cognito_user_pool.this.id

  generate_secret = false

  # SRP (Secure Remote Password) proves the user knows the password without sending it, and
  # is what Amplify's signIn() uses by default. Deliberately NOT ALLOW_USER_PASSWORD_AUTH,
  # which sends the plain password to Cognito. Refresh lets the app renew tokens silently.
  explicit_auth_flows = [
    "ALLOW_USER_SRP_AUTH",
    "ALLOW_REFRESH_TOKEN_AUTH",
  ]

  # Short-lived access tokens limit the damage of a leaked one; the long-lived refresh token
  # keeps the user signed in and can be revoked (sign out everywhere).
  access_token_validity  = var.token_validity_minutes
  id_token_validity      = var.token_validity_minutes
  refresh_token_validity = var.refresh_token_validity_days
  token_validity_units {
    access_token  = "minutes"
    id_token      = "minutes"
    refresh_token = "days"
  }
  enable_token_revocation = true

  # Sign-in and password reset answer the same way whether or not the email is registered,
  # so the API can't be used to discover who has an account.
  prevent_user_existence_errors = "ENABLED"
}
