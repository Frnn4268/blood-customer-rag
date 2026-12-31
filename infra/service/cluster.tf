resource "aws_eks_cluster" "this" {
  name                      = var.name
  version                   = var.kubernetes_version
  role_arn                  = aws_iam_role.this["cluster"].arn
  enabled_cluster_log_types = ["api", "audit", "authenticator", "controllerManager", "scheduler"]
  deletion_protection       = var.production

  vpc_config {
    subnet_ids = [for subnet in aws_subnet.nodes : subnet.id]
    # Administrators reach it from inside the network, such as through a VPN or AWS Systems Manager.
    endpoint_private_access = true
    endpoint_public_access  = false
  }

  access_config {
    authentication_mode = "API"
    # Whoever creates the cluster gets no lasting rights. `administrators` says who does.
    bootstrap_cluster_creator_admin_permissions = false
  }

  encryption_config {
    resources = ["secrets"]
    provider { key_arn = aws_kms_key.this.arn }
  }

  depends_on = [aws_iam_role_policy_attachment.this, aws_cloudwatch_log_group.this]
}

resource "aws_eks_access_entry" "administrators" {
  for_each      = toset(var.administrators)
  cluster_name  = aws_eks_cluster.this.name
  principal_arn = each.value
}

resource "aws_eks_access_policy_association" "administrators" {
  for_each      = toset(var.administrators)
  cluster_name  = aws_eks_cluster.this.name
  principal_arn = aws_eks_access_entry.administrators[each.key].principal_arn
  policy_arn    = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSClusterAdminPolicy"
  access_scope { type = "cluster" }
}

# A machine needs these to become ready.
resource "aws_eks_addon" "network" {
  for_each = {
    # Without this setting, Kubernetes accepts network policies and nothing follows them.
    vpc-cni                = { role = "network", account = "aws-node", settings = { enableNetworkPolicy = "true" } }
    kube-proxy             = {}
    eks-pod-identity-agent = {}
  }
  cluster_name                = aws_eks_cluster.this.name
  addon_name                  = each.key
  configuration_values        = try(jsonencode(each.value.settings), null)
  resolve_conflicts_on_update = "OVERWRITE"

  dynamic "pod_identity_association" {
    for_each = try([each.value.role], [])
    content {
      role_arn        = aws_iam_role.this[pod_identity_association.value].arn
      service_account = each.value.account
    }
  }
}

# These need a machine to become ready, so they have to come after it.
resource "aws_eks_addon" "this" {
  for_each = {
    coredns            = {}
    metrics-server     = {}
    aws-ebs-csi-driver = { role = "disks", account = "ebs-csi-controller-sa" }
  }
  cluster_name                = aws_eks_cluster.this.name
  addon_name                  = each.key
  configuration_values        = try(jsonencode(each.value.settings), null)
  resolve_conflicts_on_update = "OVERWRITE"

  dynamic "pod_identity_association" {
    for_each = try([each.value.role], [])
    content {
      role_arn        = aws_iam_role.this[pod_identity_association.value].arn
      service_account = each.value.account
    }
  }
  depends_on = [aws_eks_node_group.this]
}

resource "aws_eks_pod_identity_association" "this" {
  for_each = {
    external-secrets = { namespace = "external-secrets", account = "external-secrets" }
    load-balancer    = { namespace = "kube-system", account = "aws-load-balancer-controller" }
  }
  cluster_name    = aws_eks_cluster.this.name
  namespace       = each.value.namespace
  service_account = each.value.account
  role_arn        = aws_iam_role.this[each.key].arn
}

resource "aws_launch_template" "nodes" {
  name_prefix = "${var.name}-"
  # Pods cannot ask the machine for its rights: the answer does not travel further than the machine.
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }
  # Bottlerocket keeps the system and the data on two disks.
  dynamic "block_device_mappings" {
    for_each = { "/dev/xvda" = 8, "/dev/xvdb" = 60 }
    content {
      device_name = block_device_mappings.key
      ebs {
        volume_size = block_device_mappings.value
        volume_type = "gp3"
        encrypted   = true
        kms_key_id  = aws_kms_key.this.arn
      }
    }
  }
}

resource "aws_eks_node_group" "this" {
  cluster_name  = aws_eks_cluster.this.name
  node_role_arn = aws_iam_role.this["nodes"].arn
  subnet_ids    = [for subnet in aws_subnet.nodes : subnet.id]
  # A small system without a shell or a package manager.
  ami_type       = "BOTTLEROCKET_ARM_64"
  instance_types = [var.nodes.type]
  scaling_config {
    min_size     = var.nodes.min
    desired_size = var.nodes.min
    max_size     = var.nodes.max
  }
  update_config { max_unavailable = 1 }
  launch_template {
    id      = aws_launch_template.nodes.id
    version = aws_launch_template.nodes.latest_version
  }
  lifecycle { ignore_changes = [scaling_config[0].desired_size] }
  depends_on = [aws_iam_role_policy_attachment.this, aws_eks_addon.network]
}
