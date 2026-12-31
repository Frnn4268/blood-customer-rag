# Who may act as what. Pods get their rights through EKS Pod Identity, so no key exists that could leak.
locals {
  trusted = {
    cluster          = { service = "eks.amazonaws.com", policies = ["AmazonEKSClusterPolicy"] }
    nodes            = { service = "ec2.amazonaws.com", policies = ["AmazonEKSWorkerNodePolicy", "AmazonEC2ContainerRegistryPullOnly"] }
    flow-logs        = { service = "vpc-flow-logs.amazonaws.com", policies = [] }
    network          = { service = "pods.eks.amazonaws.com", policies = ["AmazonEKS_CNI_Policy"] }
    disks            = { service = "pods.eks.amazonaws.com", policies = ["service-role/AmazonEBSCSIDriverPolicy"] }
    external-secrets = { service = "pods.eks.amazonaws.com", policies = [] }
    load-balancer    = { service = "pods.eks.amazonaws.com", policies = [] }
  }
  attached = merge([for role, settings in local.trusted : { for policy in settings.policies : "${role}/${policy}" => { role = role, policy = policy } }]...)
}

resource "aws_iam_role" "this" {
  for_each = local.trusted
  name     = "${var.name}-${each.key}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = each.value.service }
      Action    = each.value.service == "pods.eks.amazonaws.com" || each.value.service == "eks.amazonaws.com" ? ["sts:AssumeRole", "sts:TagSession"] : ["sts:AssumeRole"]
      # Another account cannot use the service to reach this role.
      Condition = each.value.service == "ec2.amazonaws.com" ? {} : { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.this.account_id } }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "this" {
  for_each   = local.attached
  role       = aws_iam_role.this[each.value.role].name
  policy_arn = "arn:aws:iam::aws:policy/${each.value.policy}"
}

resource "aws_iam_role_policy" "external_secrets" {
  role = aws_iam_role.this["external-secrets"].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["secretsmanager:GetSecretValue", "secretsmanager:DescribeSecret"], Resource = [for secret in aws_secretsmanager_secret.this : secret.arn] },
      { Effect = "Allow", Action = ["kms:Decrypt"], Resource = aws_kms_key.this.arn, Condition = { StringEquals = { "kms:ViaService" = "secretsmanager.${data.aws_region.this.region}.amazonaws.com" } } },
    ]
  })
}

# The policy that the project publishes for version 3.7.1.
resource "aws_iam_role_policy" "load_balancer" {
  role   = aws_iam_role.this["load-balancer"].id
  policy = file("${path.module}/load-balancer-policy.json")
}

resource "aws_iam_role_policy" "disks" {
  role = aws_iam_role.this["disks"].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["kms:Decrypt", "kms:GenerateDataKeyWithoutPlaintext", "kms:DescribeKey"], Resource = aws_kms_key.this.arn },
      # Only to let AWS attach a disk, never to share the key with somebody.
      { Effect = "Allow", Action = ["kms:CreateGrant"], Resource = aws_kms_key.this.arn, Condition = { Bool = { "kms:GrantIsForAWSResource" = "true" } } },
    ]
  })
}
