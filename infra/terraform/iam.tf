locals {
  account_id = data.aws_caller_identity.current.account_id
  # Athena lida mal com hífen em nome de banco.
  db_prefix = replace(var.project, "-", "_")

  raw_arn     = aws_s3_bucket.layer["raw"].arn
  silver_arn  = aws_s3_bucket.layer["silver"].arn
  gold_arn    = aws_s3_bucket.layer["gold"].arn
  results_arn = aws_s3_bucket.layer["athena-results"].arn

  glue_read_actions = [
    "glue:GetDatabase",
    "glue:GetDatabases",
    "glue:GetTable",
    "glue:GetTables",
    "glue:GetPartition",
    "glue:GetPartitions",
  ]

  glue_catalog_arns = [
    "arn:aws:glue:${var.aws_region}:${local.account_id}:catalog",
    "arn:aws:glue:${var.aws_region}:${local.account_id}:database/${local.db_prefix}_*",
    "arn:aws:glue:${var.aws_region}:${local.account_id}:table/${local.db_prefix}_*/*",
  ]
}

# Ingestão: só escreve na camada raw.
data "aws_iam_policy_document" "assume_ingest" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "ingest" {
  statement {
    actions   = ["s3:ListBucket"]
    resources = [local.raw_arn]
  }

  # Só os prefixos de dados: _artefatos/ guarda o código que roda na role transform.
  statement {
    actions = ["s3:PutObject", "s3:AbortMultipartUpload"]
    resources = [
      "${local.raw_arn}/adventureworks/*",
      "${local.raw_arn}/bcb/*",
    ]
  }
}

resource "aws_iam_role" "ingest" {
  name               = "${var.project}-ingest"
  assume_role_policy = data.aws_iam_policy_document.assume_ingest.json
}

resource "aws_iam_role_policy" "ingest" {
  name   = "data-access"
  role   = aws_iam_role.ingest.id
  policy = data.aws_iam_policy_document.ingest.json
}

resource "aws_iam_role_policy_attachment" "ingest_logs" {
  role       = aws_iam_role.ingest.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# Transformação: lê a raw, escreve em silver e gold e mantém o catálogo.
data "aws_iam_policy_document" "assume_transform" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com", "glue.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "transform" {
  statement {
    actions   = ["s3:ListBucket"]
    resources = [local.raw_arn, local.silver_arn, local.gold_arn]
  }

  statement {
    actions   = ["s3:GetObject"]
    resources = ["${local.raw_arn}/*"]
  }

  statement {
    actions = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:AbortMultipartUpload"]
    resources = [
      "${local.silver_arn}/*",
      "${local.gold_arn}/*",
    ]
  }

  statement {
    actions = concat(local.glue_read_actions, [
      "glue:CreateDatabase",
      "glue:CreateTable",
      "glue:UpdateTable",
      "glue:DeleteTable",
      "glue:CreatePartition",
      "glue:BatchCreatePartition",
      "glue:DeletePartition",
      "glue:BatchDeletePartition",
    ])
    resources = local.glue_catalog_arns
  }
}

resource "aws_iam_role" "transform" {
  name               = "${var.project}-transform"
  assume_role_policy = data.aws_iam_policy_document.assume_transform.json
}

resource "aws_iam_role_policy" "transform" {
  name   = "data-access"
  role   = aws_iam_role.transform.id
  policy = data.aws_iam_policy_document.transform.json
}

resource "aws_iam_role_policy_attachment" "transform_logs" {
  role       = aws_iam_role.transform.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy_attachment" "transform_glue" {
  role       = aws_iam_role.transform.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSGlueServiceRole"
}

# Analista: consulta silver e gold pelo workgroup com limite de custo.
data "aws_iam_policy_document" "assume_analyst" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${local.account_id}:root"]
    }
  }
}

data "aws_iam_policy_document" "analyst" {
  statement {
    actions = [
      "athena:StartQueryExecution",
      "athena:StopQueryExecution",
      "athena:GetQueryExecution",
      "athena:GetQueryResults",
      "athena:GetWorkGroup",
    ]
    resources = [aws_athena_workgroup.datalake.arn]
  }

  statement {
    actions   = local.glue_read_actions
    resources = local.glue_catalog_arns
  }

  statement {
    actions   = ["s3:ListBucket", "s3:GetBucketLocation"]
    resources = [local.silver_arn, local.gold_arn, local.results_arn]
  }

  statement {
    actions   = ["s3:GetObject"]
    resources = ["${local.silver_arn}/*", "${local.gold_arn}/*"]
  }

  # A quarentena guarda a linha original, com colunas sensíveis (ADR 0001).
  statement {
    effect    = "Deny"
    actions   = ["s3:GetObject"]
    resources = ["${local.silver_arn}/_quarentena/*"]
  }

  statement {
    actions   = ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"]
    resources = ["${local.results_arn}/*"]
  }
}

resource "aws_iam_role" "analyst" {
  name               = "${var.project}-analyst"
  assume_role_policy = data.aws_iam_policy_document.assume_analyst.json
}

resource "aws_iam_role_policy" "analyst" {
  name   = "data-access"
  role   = aws_iam_role.analyst.id
  policy = data.aws_iam_policy_document.analyst.json
}

# Step Functions: só invoca as duas funções do pipeline e executa o job de vendas.
data "aws_iam_policy_document" "assume_pipeline" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["states.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

data "aws_iam_policy_document" "pipeline" {
  statement {
    actions   = ["lambda:InvokeFunction"]
    resources = [for funcao in aws_lambda_function.pipeline : funcao.arn]
  }

  # O .sync do Glue usa consulta periódica: não precisa de regra do EventBridge.
  statement {
    actions = [
      "glue:StartJobRun",
      "glue:GetJobRun",
      "glue:GetJobRuns",
      "glue:BatchStopJobRun",
    ]
    resources = [aws_glue_job.vendas_silver.arn]
  }
}

resource "aws_iam_role" "pipeline" {
  name               = "${var.project}-pipeline"
  assume_role_policy = data.aws_iam_policy_document.assume_pipeline.json
}

resource "aws_iam_role_policy" "pipeline" {
  name   = "run-pipeline"
  role   = aws_iam_role.pipeline.id
  policy = data.aws_iam_policy_document.pipeline.json
}

# Scheduler: só inicia a máquina do pipeline.
data "aws_iam_policy_document" "assume_scheduler" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

data "aws_iam_policy_document" "scheduler" {
  statement {
    actions   = ["states:StartExecution"]
    resources = [aws_sfn_state_machine.pipeline.arn]
  }
}

resource "aws_iam_role" "scheduler" {
  name               = "${var.project}-scheduler"
  assume_role_policy = data.aws_iam_policy_document.assume_scheduler.json
}

resource "aws_iam_role_policy" "scheduler" {
  name   = "start-pipeline"
  role   = aws_iam_role.scheduler.id
  policy = data.aws_iam_policy_document.scheduler.json
}
