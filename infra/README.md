# Journaly infrastructure (Terraform)

```
terraform/
  bootstrap/        one-time: the S3 bucket that holds all other Terraform state (local state)
  modules/network/  VPC, public + private subnets in 2 AZs, IGW, optional NAT, S3 endpoint
  modules/ecr/      private Docker registry for the shared API/worker image
  modules/alb/      public load balancer: HTTP, or HTTPS + HTTP->HTTPS redirect with a cert
  modules/ecs_service/  Fargate cluster, task definition, service, IAM roles, log group
  modules/database/ RDS Postgres 17, password generated into Secrets Manager
  modules/cognito/  user pool (email sign-in) + the mobile app's public client
  modules/audio_bucket/  private, encrypted, TLS-only S3 bucket for voice recordings
  envs/dev/         the dev environment: wires the modules together, state stored in S3
```

**Modules vs root modules.** `modules/*` are reusable building blocks with inputs (variables)
and outputs. You never run Terraform inside them. `bootstrap/` and `envs/dev/` are *root*
modules: you `cd` into them and run `terraform init/plan/apply`. Each has its own state.

## State and locking: why there's no DynamoDB table

Terraform records what it created in a *state file*. For a team (or you plus CI) that file
must live somewhere shared, and two runs must not write it at once, so the backend needs a lock.

- **The old way** (most tutorials, and our original roadmap): S3 bucket for state plus a
  DynamoDB table for the lock.
- **The current way** (Terraform 1.10+): the S3 backend locks by itself with `use_lockfile = true`.
  It creates a `.tflock` object using S3's atomic conditional writes. Terraform 1.11 deprecated
  the DynamoDB option.

So we only create the bucket. If you ever see a guide with `dynamodb_table = ...`, that's the
older approach.

The bucket itself needs a home for *its* state. `bootstrap/` uses local state for that: a
`terraform.tfstate` file on your laptop (gitignored). That's fine because the bucket is created
once and almost never changes. Don't delete that file. If you lose it, `terraform import` can
recover it.

## Prerequisites

1. An AWS account. Turn on **IAM Identity Center (SSO)** and create a user with
   `AdministratorAccess` for yourself. Don't create IAM users with access keys: SSO gives
   short-lived credentials that expire on their own, so nothing long-lived can leak.
2. AWS CLI v2 and Terraform >= 1.10 (`terraform version`).
3. A CLI profile:
   ```bash
   aws configure sso --profile journaly     # one time
   aws sso login --profile journaly         # when the session expires
   export AWS_PROFILE=journaly
   aws sts get-caller-identity              # confirm you're in the right account
   ```

## 1. Bootstrap the state bucket (once per account)

```bash
cd infra/terraform/bootstrap
terraform init
terraform plan            # read it: one bucket plus its versioning/encryption/policy settings
terraform apply
terraform output state_bucket_name
```

S3 bucket names are **global across every AWS customer**. That's why the name is
`journaly-tfstate-<account_id>-<region>`: the account ID makes it unique without being
hardcoded in git. The bucket has `prevent_destroy`, so `terraform destroy` refuses to delete it.

## 2. Configure the dev backend

```bash
cd ../envs/dev
cp backend.hcl.example backend.hcl        # gitignored
# edit backend.hcl: set bucket = the output from step 1
terraform init -backend-config=backend.hcl
```

## 3. Plan and apply dev

```bash
terraform plan -out=tfplan    # always read the plan before applying
terraform apply tfplan
terraform output              # vpc_id, subnet ids, ecr_repository_url, api_url, ...
```

The first apply takes ~10 minutes, mostly RDS. `api_desired_count` defaults to `0`, so no
task runs yet: there's no image in ECR and the app can't start until the pieces below exist.

## 4. Run the API (after PR 11)
## 4. Run the API (after the DATABASE_URL follow-up)

```bash
# push an image (PR 10 automates this, tagged with the git SHA)
aws ecr get-login-password | docker login --username AWS --password-stdin <registry>
docker build -t <ecr_repository_url>:<sha> backend && docker push <ecr_repository_url>:<sha>

# terraform.tfvars: api_image_tag = "<sha>", api_desired_count = 1
terraform apply
curl "$(terraform output -raw api_url)/health"
aws logs tail "$(terraform output -raw api_log_group)" --follow
```

## How requests flow (PR 9)

```
internet -> ALB (public subnets, SG: 80/443 from anywhere)
         -> ECS Fargate task :8000 (SG: only from the ALB's SG)
         -> RDS Postgres :5432 (private subnets, SG: only from the task SG)
```

Security groups reference each other instead of IP ranges, so each hop admits exactly the
previous one no matter which IPs tasks get.

**Two IAM roles per task.** The *execution role* is used by ECS itself to pull the image,
write logs, and read the DB secret it injects. The *task role* is what the Python code runs
as (boto3 finds it automatically). Each feature attaches only what it needs: `audio.tf` adds
S3 access to the audio bucket, later PRs add Bedrock and friends. Separate roles mean the app can't do the agent's job and vice versa.

**The DB password never touches Terraform.** `manage_master_user_password = true` makes RDS
generate the password and keep it in Secrets Manager. The task definition only holds the
secret's ARN, and ECS fetches the value when a task starts. Setting `password = ...` would
store it in plain text in the state file.

**Where tasks run.** NAT is off by default, so tasks run in the *public* subnets with a
public IP. That's how they reach ECR, CloudWatch, and Secrets Manager. Their security group
still only admits the ALB. Set `enable_nat_gateway = true` to move them into the private
subnets (+~$32/month). RDS is private either way.

**HTTPS is optional.** ACM certificates are free, but AWS only issues one for a domain you
prove you own (here via a DNS record in a Route 53 hosted zone). Without `domain_name` the
ALB serves plain HTTP. That's enough for a first apply and a `/health` check, but never send
real tokens or audio over it. With `domain_name` + `route53_zone_id` set, Terraform creates
the cert, validates it, points `domain_name` at the ALB, and redirects HTTP to HTTPS.

### How the app gets its database URL (PR 9b)

RDS gives us the connection as parts, not one URL, so the task receives:

| Env var | Source |
| --- | --- |
| `JOURNALY_DB_HOST`, `JOURNALY_DB_PORT`, `JOURNALY_DB_NAME` | plain env (Terraform outputs) |
| `JOURNALY_DB_USER`, `JOURNALY_DB_PASSWORD` | Secrets Manager, JSON keys of the RDS secret |

`Settings` (`backend/app/core/config.py`) builds `database_url` from them with SQLAlchemy's
`URL.create(...)`, which escapes special characters in the generated password. Gluing it
together in a shell `CMD` would break on characters like `:`, `#` or `%`. An explicit
`JOURNALY_DATABASE_URL` still wins, and a partial set of parts fails startup.

In dev/prod the built URL carries `ssl=require`, so asyncpg encrypts the connection
(Postgres 17 on RDS rejects non-TLS connections anyway: `rds.force_ssl = 1`). It doesn't
verify the server certificate yet; verify-full needs the RDS CA bundle in the image.

Still open: RDS rotates the managed password every 7 days. Running tasks keep the old value
in their env until they restart. Either force a new ECS deployment after rotation, or have
the app read the secret at runtime.

Also deferred: running `alembic upgrade head` as a one-off ECS task (the CD pipeline, PR 10).

## Sign-in and audio storage (PR 11)

```
phone --SRP sign-in--> Cognito user pool --access token--> phone
phone --Bearer <access token>--> API (verifies signature against the pool's JWKS)
phone --PUT presigned URL--> S3 audio bucket (URL signed by the API's task role)
```

The API receives `JOURNALY_COGNITO_USER_POOL_ID`, `JOURNALY_COGNITO_APP_CLIENT_ID` and
`JOURNALY_AUDIO_BUCKET` straight from the module outputs, so there's nothing to copy by hand.
The mobile app needs `terraform output cognito_user_pool_id cognito_app_client_id`.

**Cognito.** Users sign in with their email (case-insensitive); the API keys users on the
token's `sub`, which never changes. Password policy: 12+ characters with upper, lower, and a
digit. The app client is *public*: no client secret, because anything inside an app binary can
be extracted. It allows only SRP sign-in (the password never leaves the phone) and refresh
tokens. Access tokens live 1 hour, refresh tokens 30 days, and refresh tokens can be revoked.
`deletion_protection` defaults to on in the module; dev turns it off so `terraform destroy`
works. Cognito's built-in email sender is capped at about 50 emails a day. Prod should use SES.

**Audio bucket.**
- *Private:* all four public-access blocks are on and ACLs are disabled (bucket owner
  enforced). A presigned URL isn't "public access": it's a request signed with the task
  role's credentials, so that role needs `s3:PutObject`.
- *Encrypted:* SSE-S3 (AES256) at rest, free, and the app needs no KMS permissions. The bucket
  policy denies any non-HTTPS request.
- *Versioned, briefly:* an overwrite or delete keeps the old version for 7 days (an undo
  window for bugs), then it's permanently removed. Journal audio is personal data, so a
  deletion has to really happen within days, not "someday".
- *Lifecycle:* abort incomplete multipart uploads after 1 day, expire old versions as above.
  Current recordings are **never** auto-expired: they're the user's journal. Deleting audio
  after transcription would be a product decision. Orphaned audio from deleted entries is
  cleaned up by the account/entry deletion work, not by a lifecycle rule (S3 can't know an
  object is orphaned).
- *CORS:* `PUT` only, from `audio_cors_allowed_origins` (default: the Expo web dev server
  `http://localhost:8081`). Native iOS/Android uploads don't send an `Origin`, so CORS doesn't
  apply to them.
- *Task role policy:* `PutObject`/`GetObject`/`DeleteObject` on `audio/*` only (the key layout
  is `audio/<user_id>/<entry_id>.<ext>`), plus `ListBucket` on the bucket. Without
  `ListBucket`, S3 answers a HEAD for a missing key with 403 instead of 404, and the app
  relies on the 404 to mean "not uploaded yet".

Optional overrides go in `terraform.tfvars` (copy from `terraform.tfvars.example`).

## Costs to expect (us-east-1, with the defaults)

| Resource | Monthly cost |
| --- | --- |
| VPC, subnets, route tables, IGW, S3 gateway endpoint | free |
| State bucket (KBs of state) | ~$0.01 |
| ECR storage ($0.10/GB-month; the image is ~0.1–0.2 GB, up to 30 kept) | ~$0.10–$1 |
| RDS db.t4g.micro single-AZ + 20 GB gp3 (+ backups up to DB size: free) | ~$14 |
| RDS-managed secret in Secrets Manager | ~$0.40 |
| ALB ($0.0225/h + LCUs) + its 2 public IPv4s | ~$17 + ~$7 |
| ECS cluster, log group (14-day retention, small volume) | ~free |
| Cognito user pool (free up to 10,000 monthly active users) | free |
| Audio bucket ($0.023/GB-month; ~5 MB per 10-minute entry) | ~$0.01–$1 |
| **Total with `api_desired_count = 0`** | **~$40/month** |
| Each running API task (0.25 vCPU / 0.5 GB x86, 24/7) + its public IP | +~$9 + ~$3.60 |
| NAT gateway, if `enable_nat_gateway = true` | +~$32 plus $0.045/GB processed |

The ALB and RDS bill by the hour whether or not anything runs, so `terraform destroy` dev
when you're away for a while. Free-tier credits on new accounts may cover some of this.
For prod, you'd pay for: `multi_az = true` (2x RDS), NAT or VPC endpoints, 2+ tasks.

**The NAT decision.** Private subnets have no internet route by default. RDS doesn't need one.
ECS tasks and Lambdas do need to reach ECR, CloudWatch Logs, Bedrock, and Cognito. There are
three ways to give them that. PR 9 uses option 3 by default and option 1 when NAT is enabled:
1. A NAT gateway: simplest, ~$32/month.
2. Interface VPC endpoints for each service: ~$7/month per service per AZ, and that adds up fast.
3. In dev only, run tasks in public subnets with a public IP: free, a bit less locked down.

The free S3 gateway endpoint is always on, so S3 traffic never pays NAT data charges.

AWS also bills **$0.005/hour (~$3.60/month) for each public IPv4 address**, including NAT EIPs
and, later, the ALB's IPs. Set an **AWS Budget** alert (e.g. $10/month) in the Billing console
before you apply anything.

## Tear down

```bash
cd infra/terraform/envs/dev
terraform destroy             # removes everything in dev, including RDS with no final snapshot
```

The state bucket stays on purpose. To really remove it: empty all object versions, delete
the `prevent_destroy` line in `bootstrap/main.tf`, then `terraform destroy` in `bootstrap/`.

## Checks (no AWS credentials needed)

```bash
cd infra/terraform
terraform fmt -recursive -check
(cd bootstrap && terraform init -backend=false && terraform validate)
(cd envs/dev  && terraform init -backend=false && terraform validate && terraform test)
```

`validate` only checks syntax. `terraform test` runs `envs/dev/tests/plan.tftest.hcl`: a real
`plan` against a mocked AWS provider. It catches plan-time errors such as a `count` or
`for_each` that depends on an ID AWS hasn't created yet ("Invalid count argument").

`.terraform.lock.hcl` is committed in each root module. It pins exact provider versions and
checksums, the same idea as `uv.lock`, for macOS and Linux (CI). Upgrade on purpose with
`terraform init -upgrade`, then
`terraform providers lock -platform=linux_amd64 -platform=linux_arm64 -platform=darwin_arm64 -platform=darwin_amd64`.
