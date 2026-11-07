# O mesmo pacote nas duas funções e no job Glue. Só o src/: nada é instalado com pip, e o pyarrow
# da Lambda vem da layer. A entrada do job fica de fora: ela é publicada à parte, em glue.tf.
data "archive_file" "lambda" {
  type             = "zip"
  source_dir       = "${path.module}/../../src"
  output_path      = "${path.module}/.build/lambda.zip"
  output_file_mode = "0644"
  excludes         = ["**/__pycache__/**", "glue_jobs/**"]
}

locals {
  lambdas = {
    ingestao = {
      handler     = "datalake.ingestao.handler"
      role_arn    = aws_iam_role.ingest.arn
      memory_size = 256
      timeout     = 120
      layers      = []
      environment = {
        BUCKET_RAW = aws_s3_bucket.layer["raw"].bucket
      }
    }
    transformacao = {
      handler     = "datalake.transformacao.handler"
      role_arn    = aws_iam_role.transform.arn
      memory_size = 1024
      timeout     = 300
      layers      = [var.pandas_layer_arn]
      environment = {
        BUCKET_RAW           = aws_s3_bucket.layer["raw"].bucket
        BUCKET_SILVER        = aws_s3_bucket.layer["silver"].bucket
        GLUE_DATABASE_SILVER = aws_glue_catalog_database.camada["silver"].name
      }
    }
  }
}

# Criado antes da função, para o Lambda não criar o grupo sozinho, com retenção infinita.
resource "aws_cloudwatch_log_group" "lambda" {
  for_each = local.lambdas

  name              = "/aws/lambda/${var.project}-${each.key}"
  retention_in_days = 7
}

resource "aws_lambda_function" "pipeline" {
  for_each = local.lambdas

  function_name    = "${var.project}-${each.key}"
  role             = each.value.role_arn
  handler          = each.value.handler
  runtime          = "python3.12"
  architectures    = ["x86_64"]
  memory_size      = each.value.memory_size
  timeout          = each.value.timeout
  layers           = each.value.layers
  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256

  environment {
    variables = each.value.environment
  }

  depends_on = [aws_cloudwatch_log_group.lambda]
}
