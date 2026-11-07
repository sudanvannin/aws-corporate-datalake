# Só os bancos: quem registra as tabelas são a Lambda de transformação e o job, a partir do contrato.
resource "aws_glue_catalog_database" "camada" {
  for_each = toset(["silver", "gold"])

  name = "${local.db_prefix}_${each.key}"
}

# Artefatos do job. A criptografia é a SSE-S3 padrão do bucket.
resource "aws_s3_object" "glue_pacote" {
  bucket      = aws_s3_bucket.layer["raw"].bucket
  key         = "_artefatos/glue/datalake.zip"
  source      = data.archive_file.lambda.output_path
  source_hash = data.archive_file.lambda.output_base64sha256
}

resource "aws_s3_object" "glue_script" {
  bucket      = aws_s3_bucket.layer["raw"].bucket
  key         = "_artefatos/glue/vendas_silver.py"
  source      = "${path.module}/../../src/glue_jobs/vendas_silver.py"
  source_hash = filebase64sha256("${path.module}/../../src/glue_jobs/vendas_silver.py")
}

# Só custa quando roda, e só a Step Functions o inicia. Os logs vão para os grupos padrão
# /aws-glue/jobs/*, que o Terraform não cria, porque podem já existir na conta.
resource "aws_glue_job" "vendas_silver" {
  name              = "${var.project}-vendas-silver"
  role_arn          = aws_iam_role.transform.arn
  glue_version      = "5.0"
  worker_type       = "G.1X"
  number_of_workers = 2
  timeout           = 10
  max_retries       = 0
  execution_class   = "STANDARD"

  execution_property {
    max_concurrent_runs = 2
  }

  command {
    name            = "glueetl"
    python_version  = "3"
    script_location = "s3://${aws_s3_object.glue_script.bucket}/${aws_s3_object.glue_script.key}"
  }

  # --TABELA e --LOAD_DATE vêm da Step Functions a cada execução.
  default_arguments = {
    "--job-language"         = "python"
    "--job-bookmark-option"  = "job-bookmark-disable"
    "--extra-py-files"       = "s3://${aws_s3_object.glue_pacote.bucket}/${aws_s3_object.glue_pacote.key}"
    "--BUCKET_RAW"           = aws_s3_bucket.layer["raw"].bucket
    "--BUCKET_SILVER"        = aws_s3_bucket.layer["silver"].bucket
    "--GLUE_DATABASE_SILVER" = aws_glue_catalog_database.camada["silver"].name
  }
}
