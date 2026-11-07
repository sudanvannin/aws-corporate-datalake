variable "project" {
  description = "Prefixo dos recursos."
  type        = string
  default     = "corp-datalake"
}

variable "aws_region" {
  description = "Região do projeto. us-east-1 é bem mais barata que sa-east-1."
  type        = string
  default     = "us-east-1"
}

variable "alert_email" {
  description = "E-mail que recebe os alertas de orçamento."
  type        = string
}

variable "budget_usd" {
  description = "Orçamento mensal, em dólares, que dispara os alertas."
  type        = number
  default     = 1
}

variable "athena_query_limit_mb" {
  description = "Máximo de MB lidos por consulta no Athena. A AWS exige no mínimo 10."
  type        = number
  default     = 100

  validation {
    condition     = var.athena_query_limit_mb >= 10
    error_message = "O limite por consulta do Athena precisa ser de pelo menos 10 MB."
  }
}

variable "pandas_layer_arn" {
  description = "Layer do AWS SDK for pandas, fonte do pyarrow em produção: versão 3.18.0, Python 3.12, x86_64, us-east-1."
  type        = string
  default     = "arn:aws:lambda:us-east-1:336392948345:layer:AWSSDKPandas-Python312:32"

  validation {
    condition     = can(regex("^arn:aws:lambda:[a-z0-9-]+:[0-9]{12}:layer:[A-Za-z0-9_-]+:[0-9]+$", var.pandas_layer_arn))
    error_message = "pandas_layer_arn precisa ser o ARN de uma layer, com a versão."
  }
}

variable "pipeline_schedule_state" {
  description = "Estado do agendamento do pipeline: ENABLED ou DISABLED."
  type        = string
  default     = "DISABLED"

  validation {
    condition     = contains(["ENABLED", "DISABLED"], var.pipeline_schedule_state)
    error_message = "pipeline_schedule_state precisa ser ENABLED ou DISABLED."
  }
}

variable "github_repository" {
  description = "Repositório, no formato dono/repo, cujo branch main pode assumir a role dbt por OIDC. Sem ele, nada de OIDC é criado."
  type        = string
  default     = null

  validation {
    condition     = var.github_repository == null || can(regex("^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$", var.github_repository))
    error_message = "github_repository precisa estar no formato dono/repo, sem curinga."
  }
}

variable "redshift_enabled" {
  description = "Cria o Redshift Serverless da demonstração. Com false, nada do Redshift existe (ADR 0002)."
  type        = bool
  default     = false
}

variable "redshift_max_capacity" {
  description = "Teto de capacidade do Redshift Serverless, em RPU. Um valor maior custa mais por hora de uso."
  type        = number
  default     = 4

  validation {
    condition     = var.redshift_max_capacity >= 4
    error_message = "redshift_max_capacity precisa ser de pelo menos 4 RPU."
  }
}
