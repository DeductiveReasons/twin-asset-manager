# Twin Asset Manager on AWS: the page on S3 behind CloudFront, the API on Lambda behind API Gateway (signed in with
# Cognito, checked before the function runs), records in DynamoDB, images in a bucket served at /assets/, packages and
# proofs in a private bucket, and the destinations' API keys in one secret (src/tam/aws.py). Deployed by scripts/deploy.py.
terraform {
  required_version = ">= 1.10"

  backend "s3" {
    bucket       = "funnelengine-tfstate-248033170979"
    key          = "tam/terraform.tfstate"
    region       = "us-east-2"
    encrypt      = true
    use_lockfile = true
  }

  required_providers {
    aws     = { source = "hashicorp/aws", version = "~> 5.0" }
    archive = { source = "hashicorp/archive", version = "~> 2.4" }
  }
}

variable "name" {
  description = "Prefix for every resource."
  type        = string
  default     = "tam"
}

variable "region" {
  type    = string
  default = "us-east-2"
}

variable "profile" {
  description = "AWS CLI profile. Empty: credentials from the environment."
  type        = string
  default     = ""
}

variable "user_pool_id" {
  description = "The Cognito user pool people sign in with: the Twin Marketing Engine's, so the same people use both."
  type        = string
  default     = "us-east-2_CUsQopx9P"
}

variable "user_pool_domain" {
  description = "That pool's sign-in domain prefix."
  type        = string
  default     = "funnelengine-248033170979"
}

provider "aws" {
  region  = var.region
  profile = var.profile == "" ? null : var.profile
  default_tags {
    tags = { Project = var.name, ManagedBy = "terraform" }
  }
}

data "aws_caller_identity" "current" {}

locals {
  prefix = var.name
  suffix = data.aws_caller_identity.current.account_id
  site   = "https://${aws_cloudfront_distribution.site.domain_name}"
}

# --- storage --------------------------------------------------------------------------------------------------------
resource "aws_s3_bucket" "ui" {
  bucket        = "${local.prefix}-ui-${local.suffix}"
  force_destroy = true
}

# Private files: packages, proof PDFs and dry runs.
resource "aws_s3_bucket" "data" {
  bucket        = "${local.prefix}-data-${local.suffix}"
  force_destroy = true
}

# The images themselves (and QR codes): public, through CloudFront only, at <site>/assets/...
resource "aws_s3_bucket" "assets" {
  bucket        = "${local.prefix}-assets-${local.suffix}"
  force_destroy = true
}

# The browser puts an upload straight into the bucket, with a form the API signs for that one file.
resource "aws_s3_bucket_cors_configuration" "assets" {
  bucket = aws_s3_bucket.assets.id
  cors_rule {
    allowed_methods = ["POST", "GET", "HEAD"]
    allowed_origins = ["*"] # the form is signed for one file; the origin isn't what protects it
    allowed_headers = ["*"]
    max_age_seconds = 3600
  }
}

resource "aws_dynamodb_table" "records" {
  name         = local.prefix
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"
  range_key    = "sk"
  attribute {
    name = "pk"
    type = "S"
  }
  attribute {
    name = "sk"
    type = "S"
  }
  point_in_time_recovery { enabled = true }
}

resource "aws_s3_bucket_versioning" "data" {
  bucket = aws_s3_bucket.data.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_lifecycle_configuration" "data" {
  bucket = aws_s3_bucket.data.id
  rule {
    id     = "old-versions-30-days"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration { noncurrent_days = 30 }
  }
  rule {
    id     = "packages-proofs-and-dry-runs-120-days" # their links have long expired by then
    status = "Enabled"
    filter {}
    expiration { days = 120 }
  }
}

resource "aws_s3_bucket_public_access_block" "all" {
  for_each                = { ui = aws_s3_bucket.ui.id, data = aws_s3_bucket.data.id, assets = aws_s3_bucket.assets.id }
  bucket                  = each.value
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "all" {
  for_each = { ui = aws_s3_bucket.ui.id, data = aws_s3_bucket.data.id, assets = aws_s3_bucket.assets.id }
  bucket   = each.value
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

# --- the destinations' API keys ------------------------------------------------------------------------------------------
# {destination id: {api_key}}: written by the page (Destinations), never by Terraform after the first time.
resource "aws_secretsmanager_secret" "destinations" {
  name                    = "${local.prefix}/destinations"
  description             = "Twin Asset Manager: each destination's API key, by destination id. Changed from the Destinations page."
  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret_version" "destinations" {
  secret_id     = aws_secretsmanager_secret.destinations.id
  secret_string = "{}"
  lifecycle { ignore_changes = [secret_string] }
}

# --- the functions ----------------------------------------------------------------------------------------------------
data "archive_file" "bundle" {
  type        = "zip"
  source_dir  = "${path.module}/../src"
  excludes    = ["tam/__pycache__", "tam/_vendor/__pycache__", "tam/_vendor/segno/__pycache__"]
  output_path = "${path.module}/build/lambda.zip"
}

data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "fn" {
  name               = "${local.prefix}-fn"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

resource "aws_iam_role_policy_attachment" "logs" {
  role       = aws_iam_role.fn.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

data "aws_iam_policy_document" "fn" {
  statement {
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:Query"]
    resources = [aws_dynamodb_table.records.arn]
  }
  statement {
    actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.assets.arn}/assets/*", "${aws_s3_bucket.data.arn}/*"]
  }
  statement {
    actions   = ["s3:ListBucket"] # so a file that isn't there yet answers "not found", not "denied"
    resources = [aws_s3_bucket.assets.arn, aws_s3_bucket.data.arn]
  }
  statement {
    actions   = ["secretsmanager:GetSecretValue", "secretsmanager:PutSecretValue"]
    resources = [aws_secretsmanager_secret.destinations.arn]
  }
}

resource "aws_iam_role_policy" "fn" {
  role   = aws_iam_role.fn.id
  policy = data.aws_iam_policy_document.fn.json
}

locals {
  functions = {
    api = { handler = "tam.aws.api_handler", timeout = 29, memory = 1024 }
  }
}

resource "aws_cloudwatch_log_group" "fn" {
  for_each          = local.functions
  name              = "/aws/lambda/${local.prefix}-${each.key}"
  retention_in_days = 30
}

resource "aws_lambda_function" "fn" {
  for_each         = local.functions
  function_name    = "${local.prefix}-${each.key}"
  role             = aws_iam_role.fn.arn
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  handler          = each.value.handler
  timeout          = each.value.timeout
  memory_size      = each.value.memory
  filename         = data.archive_file.bundle.output_path
  source_code_hash = data.archive_file.bundle.output_base64sha256
  environment {
    variables = {
      TABLE               = aws_dynamodb_table.records.name
      ASSET_BUCKET        = aws_s3_bucket.assets.id
      DATA_BUCKET         = aws_s3_bucket.data.id
      DESTINATIONS_SECRET = aws_secretsmanager_secret.destinations.arn
      PUBLIC_BASE_URL     = local.site
      TAM_QUIET           = "" # set to 1 to stop logging each change and delivery
    }
  }
  depends_on = [aws_cloudwatch_log_group.fn, aws_iam_role_policy.fn]
}

# --- sign-in: a client of its own on the Marketing Engine's user pool -------------------------------------------------
resource "aws_cognito_user_pool_client" "page" {
  name                                 = "${local.prefix}-page"
  user_pool_id                         = var.user_pool_id
  generate_secret                      = false
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email"]
  supported_identity_providers         = ["COGNITO"]
  callback_urls                        = ["${local.site}/"]
  logout_urls                          = ["${local.site}/"]
  id_token_validity                    = 8
  token_validity_units { id_token = "hours" }
  prevent_user_existence_errors = "ENABLED"
}

# --- the API ----------------------------------------------------------------------------------------------------------
resource "aws_apigatewayv2_api" "api" {
  name          = local.prefix
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.api.id
  name        = "$default"
  auto_deploy = true
  default_route_settings {
    throttling_rate_limit  = 20
    throttling_burst_limit = 40
  }
}

resource "aws_apigatewayv2_integration" "fn" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.fn["api"].invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_authorizer" "cognito" {
  api_id           = aws_apigatewayv2_api.api.id
  name             = "cognito"
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]
  jwt_configuration {
    audience = [aws_cognito_user_pool_client.page.id]
    issuer   = "https://cognito-idp.${var.region}.amazonaws.com/${var.user_pool_id}"
  }
}

resource "aws_apigatewayv2_route" "page" {
  for_each           = toset(["GET", "POST", "PATCH", "DELETE"])
  api_id             = aws_apigatewayv2_api.api.id
  route_key          = "${each.key} /api/{proxy+}"
  target             = "integrations/${aws_apigatewayv2_integration.fn.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

# A package or a proof PDF handed to a partner: no sign-in, the random token in the address is the key.
resource "aws_apigatewayv2_route" "public" {
  api_id    = aws_apigatewayv2_api.api.id
  route_key = "GET /p/{proxy+}"
  target    = "integrations/${aws_apigatewayv2_integration.fn.id}"
}

resource "aws_lambda_permission" "api" {
  statement_id  = "apigw"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn["api"].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}

# --- one address: the page, and /api/* (never cached) -----------------------------------------------------------------
resource "aws_cloudfront_origin_access_control" "s3" {
  name                              = "${local.prefix}-s3"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

data "aws_cloudfront_cache_policy" "optimized" { name = "Managed-CachingOptimized" }
data "aws_cloudfront_cache_policy" "disabled" { name = "Managed-CachingDisabled" }
data "aws_cloudfront_origin_request_policy" "api" { name = "Managed-AllViewerExceptHostHeader" }
data "aws_cloudfront_response_headers_policy" "security" { name = "Managed-SecurityHeadersPolicy" }

resource "aws_cloudfront_distribution" "site" {
  enabled             = true
  comment             = "Twin Asset Manager"
  default_root_object = "index.html"
  price_class         = "PriceClass_100"

  origin {
    origin_id                = "ui"
    domain_name              = aws_s3_bucket.ui.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.s3.id
  }
  origin {
    origin_id                = "assets"
    domain_name              = aws_s3_bucket.assets.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.s3.id
  }
  origin {
    origin_id   = "api"
    domain_name = replace(aws_apigatewayv2_api.api.api_endpoint, "https://", "")
    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = "https-only"
      origin_ssl_protocols   = ["TLSv1.2"]
    }
  }

  default_cache_behavior {
    target_origin_id           = "ui"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    cache_policy_id            = data.aws_cloudfront_cache_policy.optimized.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id
    compress                   = true
  }

  ordered_cache_behavior {
    path_pattern             = "/api/*"
    target_origin_id         = "api"
    viewer_protocol_policy   = "https-only"
    allowed_methods          = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
    cached_methods           = ["GET", "HEAD"]
    cache_policy_id          = data.aws_cloudfront_cache_policy.disabled.id
    origin_request_policy_id = data.aws_cloudfront_origin_request_policy.api.id
  }

  ordered_cache_behavior {
    path_pattern             = "/p/*"
    target_origin_id         = "api"
    viewer_protocol_policy   = "https-only"
    allowed_methods          = ["GET", "HEAD"]
    cached_methods           = ["GET", "HEAD"]
    cache_policy_id          = data.aws_cloudfront_cache_policy.disabled.id
    origin_request_policy_id = data.aws_cloudfront_origin_request_policy.api.id
  }

  ordered_cache_behavior {
    path_pattern           = "/assets/*"
    target_origin_id       = "assets"
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    cache_policy_id        = data.aws_cloudfront_cache_policy.optimized.id
    compress               = true
  }

  restrictions {
    geo_restriction { restriction_type = "none" }
  }
  viewer_certificate { cloudfront_default_certificate = true }
}

data "aws_iam_policy_document" "ui_bucket" {
  statement {
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.ui.arn}/*"]
    principals {
      type        = "Service"
      identifiers = ["cloudfront.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "AWS:SourceArn"
      values   = [aws_cloudfront_distribution.site.arn]
    }
  }
}

resource "aws_s3_bucket_policy" "ui" {
  bucket = aws_s3_bucket.ui.id
  policy = data.aws_iam_policy_document.ui_bucket.json
}

data "aws_iam_policy_document" "assets_bucket" {
  statement {
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.assets.arn}/assets/*"]
    principals {
      type        = "Service"
      identifiers = ["cloudfront.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "AWS:SourceArn"
      values   = [aws_cloudfront_distribution.site.arn]
    }
  }
}

resource "aws_s3_bucket_policy" "assets" {
  bucket = aws_s3_bucket.assets.id
  policy = data.aws_iam_policy_document.assets_bucket.json
}

output "site_url" { value = local.site }
output "ui_bucket" { value = aws_s3_bucket.ui.id }
output "data_bucket" { value = aws_s3_bucket.data.id }
output "distribution_id" { value = aws_cloudfront_distribution.site.id }
output "cognito_domain" { value = "${var.user_pool_domain}.auth.${var.region}.amazoncognito.com" }
output "cognito_client_id" { value = aws_cognito_user_pool_client.page.id }
output "destinations_secret" { value = aws_secretsmanager_secret.destinations.name }
output "assets_bucket" { value = aws_s3_bucket.assets.id }
output "table" { value = aws_dynamodb_table.records.name }
output "region" { value = var.region }
