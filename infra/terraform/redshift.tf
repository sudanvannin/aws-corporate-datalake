# Redshift Serverless da demonstração (ADR 0002). Com redshift_enabled = false, nada aqui existe.
data "aws_vpc" "padrao" {
  count = var.redshift_enabled ? 1 : 0

  default = true
}

data "aws_subnets" "padrao" {
  count = var.redshift_enabled ? 1 : 0

  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.padrao[0].id]
  }
}

data "aws_security_group" "padrao" {
  count = var.redshift_enabled ? 1 : 0

  name   = "default"
  vpc_id = data.aws_vpc.padrao[0].id
}

# A senha fica no Secrets Manager, gerenciada pelo Redshift, e não passa pelo state.
resource "aws_redshiftserverless_namespace" "demo" {
  count = var.redshift_enabled ? 1 : 0

  namespace_name        = var.project
  db_name               = "demo"
  admin_username        = "admin_demo"
  manage_admin_password = true
  iam_roles             = [aws_iam_role.redshift[0].arn]
  default_iam_role_arn  = aws_iam_role.redshift[0].arn
}

# A documentação não informa o mínimo aceito em max_capacity. Se a AWS recusar 4, o apply falha
# sem criar o workgroup, o que é seguro para o custo.
resource "aws_redshiftserverless_workgroup" "demo" {
  count = var.redshift_enabled ? 1 : 0

  workgroup_name       = var.project
  namespace_name       = aws_redshiftserverless_namespace.demo[0].namespace_name
  base_capacity        = 4
  max_capacity         = var.redshift_max_capacity
  publicly_accessible  = false
  enhanced_vpc_routing = false
  subnet_ids           = data.aws_subnets.padrao[0].ids
  security_group_ids   = [data.aws_security_group.padrao[0].id]
}

# A AWS confere o limite periodicamente, então o gasto pode passar um pouco dos 2 RPU-hora.
resource "aws_redshiftserverless_usage_limit" "demo" {
  count = var.redshift_enabled ? 1 : 0

  resource_arn  = aws_redshiftserverless_workgroup.demo[0].arn
  usage_type    = "serverless-compute"
  period        = "daily"
  amount        = 2
  breach_action = "deactivate"
}
