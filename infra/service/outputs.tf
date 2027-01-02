output "cluster_settings" {
  description = "What deploy/flux/clusters/<name>/cluster.yaml needs. None of it is a secret."
  value = {
    cluster_name    = aws_eks_cluster.this.name
    region          = data.aws_region.this.region
    vpc_id          = aws_vpc.this.id
    secrets_prefix  = var.name
    host            = var.host
    database_host   = aws_db_instance.this.address
    database_cidr   = var.cidr
    database_admin  = aws_db_instance.this.username
    certificate_arn = aws_acm_certificate_validation.this.certificate_arn
    waf_arn         = aws_wafv2_web_acl.this.arn
    key_arn         = aws_kms_key.this.arn
    # Text, because a ConfigMap holds nothing else.
    passwords_version = tostring(var.passwords_version)
  }
}
