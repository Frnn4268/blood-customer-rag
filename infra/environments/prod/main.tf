terraform {
  # Fill in your bucket. It has to exist, with versions and encryption, before the first run.
  backend "s3" {
    bucket       = "CHANGE-ME"
    key          = "blood-customer-rag/prod.tfstate"
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = "us-east-1"
  default_tags {
    tags = { Service = "blood-customer-rag", Environment = "prod", ManagedBy = "terraform" }
  }
}

variable "dns_zone_id" { type = string }
variable "administrators" { type = list(string) }
variable "alert_email" { type = string }

module "service" {
  source             = "../../service"
  name               = "rag-prod"
  production         = true
  host               = "rag.example.com"
  nodes              = { type = "m7g.large", min = 3, max = 9 }
  database_type      = "db.m7g.large"
  monthly_budget_usd = 1200
  dns_zone_id        = var.dns_zone_id
  administrators     = var.administrators
  alert_email        = var.alert_email
}

output "cluster_settings" { value = module.service.cluster_settings }
