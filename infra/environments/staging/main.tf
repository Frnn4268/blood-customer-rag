terraform {
  # Fill in your bucket. It has to exist, with versions and encryption, before the first run.
  backend "s3" {
    bucket       = "CHANGE-ME"
    key          = "blood-customer-rag/staging.tfstate"
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = "us-east-1"
  default_tags {
    tags = { Service = "blood-customer-rag", Environment = "staging", ManagedBy = "terraform" }
  }
}

variable "dns_zone_id" { type = string }
variable "administrators" { type = list(string) }
variable "alert_email" { type = string }

module "service" {
  source             = "../../service"
  name               = "rag-staging"
  production         = false
  host               = "rag-staging.example.com"
  nodes              = { type = "t4g.large", min = 2, max = 4 }
  database_type      = "db.t4g.small"
  monthly_budget_usd = 400
  dns_zone_id        = var.dns_zone_id
  administrators     = var.administrators
  alert_email        = var.alert_email
}

output "cluster_settings" { value = module.service.cluster_settings }
