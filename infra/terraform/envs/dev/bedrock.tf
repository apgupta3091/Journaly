# Let the API task call Claude on Amazon Bedrock (PR 14).
#
# The app uses the "bedrock-mantle" endpoint (AnthropicBedrockMantle in the Python SDK), which
# serves Anthropic's Messages API on AWS. IAM authorizes it with its own service prefix:
#   - bedrock-mantle:CreateInference   one Messages API call (streaming or not)
#   - bedrock-mantle:CountTokens       token counting, for budgeting long prompts
# Its only resource type is a Mantle "project" (every account has a default one), so we
# scope by model with the bedrock-mantle:Model condition key instead.
#
# We also grant bedrock:InvokeModel(+WithResponseStream), the classic "bedrock-runtime"
# actions, on the same models' foundation-model ARNs. The app doesn't use that endpoint today;
# it's the only route for a few models (e.g. Claude Fable 5.2), so switching later is a code
# change, not an IAM one.
#
# Least privilege: list exactly the models app/ai/tasks.py uses (plus any value you plan to
# set in JOURNALY_LLM_MODEL_OVERRIDE), never "*". A new model is a deliberate change here.

locals {
  bedrock_model_ids = [
    "anthropic.claude-opus-5-5", # DEFAULT_MODEL in backend/app/ai/tasks.py
  ]
}

# Named for this file so it can't collide with a data source another file adds later.
data "aws_caller_identity" "bedrock" {}

data "aws_iam_policy_document" "bedrock_invoke" {
  statement {
    sid       = "ClaudeViaMantle"
    actions   = ["bedrock-mantle:CreateInference", "bedrock-mantle:CountTokens"]
    resources = ["arn:aws:bedrock-mantle:${var.region}:${data.aws_caller_identity.bedrock.account_id}:project/*"]

    condition {
      test     = "StringEquals"
      variable = "bedrock-mantle:Model"
      values   = local.bedrock_model_ids
    }
  }

  statement {
    sid     = "ClaudeViaBedrockRuntime"
    actions = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    # Foundation models are AWS-owned, so their ARNs have no account ID.
    resources = [for id in local.bedrock_model_ids : "arn:aws:bedrock:${var.region}::foundation-model/${id}"]
  }
}

# An inline policy on the task role: it lives and dies with the role, and only this service
# gets it. (Use a managed policy when several roles need the same permissions.)
resource "aws_iam_role_policy" "api_bedrock" {
  name   = "${local.name}-api-bedrock"
  role   = module.api.task_role_name
  policy = data.aws_iam_policy_document.bedrock_invoke.json
}
