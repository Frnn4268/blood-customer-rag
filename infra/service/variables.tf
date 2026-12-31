variable "name" {
  description = "Name of the environment, such as rag-prod. Every resource carries it."
  type        = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,20}$", var.name))
    error_message = "Use 3 to 21 lowercase letters, digits and hyphens."
  }
}

variable "production" {
  description = "Copies in several zones, long backups, and no deletion by accident."
  type        = bool
}

variable "host" {
  description = "Public name of the service, inside the DNS zone."
  type        = string
}

variable "dns_zone_id" {
  description = "Route 53 zone that proves that the certificate is yours."
  type        = string
}

variable "cidr" {
  description = "Addresses of the network. A /16 leaves room for every pod."
  type        = string
  default     = "10.0.0.0/16"
  validation {
    condition     = can(regex("/16$", var.cidr))
    error_message = "The subnets are calculated for a /16."
  }
}

variable "kubernetes_version" {
  type    = string
  default = "1.35"
}

variable "administrators" {
  description = "ARNs of the IAM roles that administer the cluster. People sign in to them, so there are no lasting keys."
  type        = list(string)
  validation {
    condition     = length(var.administrators) > 0 && alltrue([for arn in var.administrators : can(regex(":role/", arn))])
    error_message = "Name at least one role. Users and root are not accepted."
  }
}

variable "nodes" {
  description = "Machines of the cluster."
  type        = object({ type = string, min = number, max = number })
}

variable "database_type" {
  type = string
}

variable "monthly_budget_usd" {
  description = "A message goes out at 80 % of it and when the forecast is above it. It stops nothing."
  type        = number
}

variable "alert_email" {
  type = string
}

variable "passwords_version" {
  description = "Raise it by one to give every service a new password. Read docs/operations/aws.md first."
  type        = number
  default     = 1
}
