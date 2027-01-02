# The passwords go from memory into Secrets Manager. The state and the plan never hold them.
locals {
  logins = ["migrator", "api", "agents", "ingest", "reports"]
  secrets = {
    api       = ["db_api"]
    agents    = ["db_agents", "graph_agents"]
    ingest    = ["db_ingest", "graph_ingest"]
    graph     = ["graph_agents", "graph_ingest"]
    migrate   = ["db_migrator"]
    grafana   = ["grafana_admin"]
    bootstrap = concat(["postgres_admin"], [for login in local.logins : "db_${login}"])
  }
}

ephemeral "random_password" "this" {
  for_each = toset(flatten(values(local.secrets)))
  length   = 40
  # Without symbols, because some of these become part of a URL.
  special = false
}

resource "aws_secretsmanager_secret" "this" {
  # These stay empty: you write the key of Anthropic, the two certificates and where alerts go. See docs/operations/aws.md.
  for_each                = toset(concat(keys(local.secrets), ["anthropic", "gateway-tls", "graph-tls", "alerts"]))
  name                    = "${var.name}/${each.key}"
  kms_key_id              = aws_kms_key.this.arn
  recovery_window_in_days = var.production ? 30 : 7
}

resource "aws_secretsmanager_secret_version" "this" {
  for_each                 = local.secrets
  secret_id                = aws_secretsmanager_secret.this[each.key].id
  secret_string_wo         = jsonencode({ for name in each.value : "${name}_password" => ephemeral.random_password.this[name].result })
  secret_string_wo_version = var.passwords_version
}
