# Só os bancos: quem registra as tabelas é a Lambda de transformação, a partir do contrato.
resource "aws_glue_catalog_database" "camada" {
  for_each = toset(["silver", "gold"])

  name = "${local.db_prefix}_${each.key}"
}
