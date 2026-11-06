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
