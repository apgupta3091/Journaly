# Journaly infrastructure (Terraform)

```
terraform/
  bootstrap/        one-time: the S3 bucket that holds all other Terraform state (local state)
  modules/network/  VPC, public + private subnets in 2 AZs, IGW, optional NAT, S3 endpoint
  modules/ecr/      private Docker registry for the shared API/worker image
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
terraform output              # vpc_id, subnet ids, ecr_repository_url
```

Optional overrides go in `terraform.tfvars` (copy from `terraform.tfvars.example`).

## Costs to expect (us-east-1, with the defaults)

| Resource | Monthly cost |
| --- | --- |
| VPC, subnets, route tables, IGW, S3 gateway endpoint | free |
| State bucket (KBs of state) | ~$0.01 |
| ECR storage ($0.10/GB-month; the image is ~0.1–0.2 GB, up to 30 kept) | ~$0.10–$1 |
| **Total idle** | **~$1/month or less** |
| NAT gateway, if `enable_nat_gateway = true` | +~$32 plus $0.045/GB processed |

**The NAT decision.** Private subnets have no internet route by default. RDS doesn't need one.
ECS tasks and Lambdas do need to reach ECR, CloudWatch Logs, Bedrock, and Cognito. There are
three ways to give them that, and PR 9 picks one:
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
terraform destroy             # removes VPC + ECR (force_delete is on in dev, images go too)
```

The state bucket stays on purpose. To really remove it: empty all object versions, delete
the `prevent_destroy` line in `bootstrap/main.tf`, then `terraform destroy` in `bootstrap/`.

## Checks (no AWS credentials needed)

```bash
cd infra/terraform
terraform fmt -recursive -check
(cd bootstrap && terraform init -backend=false && terraform validate)
(cd envs/dev  && terraform init -backend=false && terraform validate)
```

`.terraform.lock.hcl` is committed in each root module. It pins exact provider versions and
checksums, the same idea as `uv.lock`, for macOS and Linux (CI). Upgrade on purpose with
`terraform init -upgrade`, then
`terraform providers lock -platform=linux_amd64 -platform=linux_arm64 -platform=darwin_arm64 -platform=darwin_amd64`.
