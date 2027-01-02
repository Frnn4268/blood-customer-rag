# Runs without an account: the answers of AWS are made up. It checks what we ask for, not what AWS accepts.
mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-east-1a", "us-east-1b", "us-east-1c", "us-east-1d"] }
  }
  mock_data "aws_caller_identity" {
    defaults = { account_id = "111122223333" }
  }
  mock_data "aws_region" {
    defaults = { region = "us-east-1" }
  }
  mock_resource "aws_launch_template" {
    defaults = { id = "lt-0123456789abcdef0" }
  }
  mock_resource "aws_kms_key" {
    defaults = { arn = "arn:aws:kms:us-east-1:111122223333:key/11111111-2222-3333-4444-555555555555" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::111122223333:role/example" }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = { arn = "arn:aws:logs:us-east-1:111122223333:log-group:example" }
  }
  mock_resource "aws_wafv2_web_acl" {
    defaults = { arn = "arn:aws:wafv2:us-east-1:111122223333:regional/webacl/example/1" }
  }
  mock_resource "aws_acm_certificate" {
    defaults = { arn = "arn:aws:acm:us-east-1:111122223333:certificate/example" }
  }
  mock_resource "aws_secretsmanager_secret" {
    defaults = { arn = "arn:aws:secretsmanager:us-east-1:111122223333:secret:example" }
  }
}

variables {
  name               = "rag-test"
  production         = true
  host               = "rag.example.com"
  dns_zone_id        = "Z0000000000000"
  administrators     = ["arn:aws:iam::111122223333:role/administrators"]
  nodes              = { type = "m7g.large", min = 3, max = 6 }
  database_type      = "db.m7g.large"
  monthly_budget_usd = 1000
  alert_email        = "alerts@example.com"
}

run "production_is_closed_and_survives_a_zone" {
  command = plan

  assert {
    condition     = !aws_eks_cluster.this.vpc_config[0].endpoint_public_access && aws_eks_cluster.this.vpc_config[0].endpoint_private_access
    error_message = "The cluster can be reached from the internet."
  }
  assert {
    condition     = !aws_eks_cluster.this.access_config[0].bootstrap_cluster_creator_admin_permissions
    error_message = "Whoever creates the cluster keeps rights that nobody wrote down."
  }
  assert {
    condition     = length(aws_eks_cluster.this.enabled_cluster_log_types) == 5
    error_message = "Part of the audit log of the cluster is missing."
  }
  assert {
    condition     = !aws_db_instance.this.publicly_accessible && aws_db_instance.this.storage_encrypted && aws_db_instance.this.multi_az
    error_message = "The database is public, not encrypted, or in one zone."
  }
  assert {
    condition     = aws_db_instance.this.deletion_protection && !aws_db_instance.this.skip_final_snapshot && aws_db_instance.this.backup_retention_period == 35
    error_message = "The data of production can be lost by accident."
  }
  assert {
    condition     = one([for p in aws_db_parameter_group.this.parameter : p.value if p.name == "rds.force_ssl"]) == "1"
    error_message = "The database accepts connections without TLS."
  }
  assert {
    condition     = length(aws_nat_gateway.this) == 3
    error_message = "The exit to the internet depends on one zone."
  }
  assert {
    condition     = length(aws_route_table.database.route) == 0
    error_message = "The database has a way out of the network."
  }
  assert {
    condition     = aws_launch_template.nodes.metadata_options[0].http_tokens == "required" && aws_launch_template.nodes.metadata_options[0].http_put_response_hop_limit == 1
    error_message = "A pod can take the rights of its machine."
  }
  assert {
    condition     = jsondecode(aws_eks_addon.network["vpc-cni"].configuration_values).enableNetworkPolicy == "true"
    error_message = "Nothing enforces the network policies."
  }
}

run "secrets_match_what_the_cluster_asks_for" {
  command = plan

  assert {
    condition     = toset(keys(aws_secretsmanager_secret.this)) == toset(flatten(regexall("secrets_prefix}/([a-z-]+)", file("../../deploy/flux/app/secrets.yaml"))))
    error_message = "Flux asks for other secrets than these."
  }
  assert {
    condition     = length(setintersection(keys(aws_secretsmanager_secret_version.this), ["anthropic", "gateway-tls", "graph-tls", "alerts"])) == 0
    error_message = "The key of Anthropic and the certificates belong to the owner, and are not written here."
  }
}

run "flux_gets_every_setting_that_it_needs" {
  command = plan

  # The rest of them say who signs people in, and which version runs.
  assert {
    condition = setsubtract(keys(yamldecode(file("../../deploy/flux/clusters/example/cluster.yaml")).data), keys(output.cluster_settings)) == toset(
    ["chart_version", "identity_issuer", "identity_jwks_uri"])
    error_message = "The settings that Flux reads are not those that Terraform prints."
  }
}

run "the_firewall_blocks_and_stores_no_requests" {
  command = plan

  assert {
    condition     = length(aws_wafv2_web_acl.this.rule) == 4
    error_message = "A rule of the firewall is missing."
  }
  assert {
    condition     = alltrue([for rule in aws_wafv2_web_acl.this.rule : !rule.visibility_config[0].sampled_requests_enabled])
    error_message = "The firewall keeps samples of requests, with their questions."
  }
}

run "other_environments_cost_less" {
  command = plan
  variables { production = false }

  assert {
    condition     = length(aws_nat_gateway.this) == 1 && !aws_db_instance.this.multi_az
    error_message = "A test environment pays for three zones."
  }
}

run "people_with_lasting_keys_are_refused" {
  command = plan
  variables { administrators = ["arn:aws:iam::111122223333:user/somebody"] }
  expect_failures = [var.administrators]
}

run "nobody_is_refused_too" {
  command = plan
  variables { administrators = [] }
  expect_failures = [var.administrators]
}
