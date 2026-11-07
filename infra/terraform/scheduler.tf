# Desligado por padrão: o ambiente é destruído a cada sessão e não deve rodar sozinho.
resource "aws_scheduler_schedule" "pipeline" {
  name                         = "${var.project}-pipeline"
  schedule_expression          = "cron(0 6 * * ? *)"
  schedule_expression_timezone = "America/Sao_Paulo"
  state                        = var.pipeline_schedule_state

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_sfn_state_machine.pipeline.arn
    role_arn = aws_iam_role.scheduler.arn
    # Sem load_date: a máquina usa a data UTC do início da execução.
    input = jsonencode({})
  }

  depends_on = [aws_iam_role_policy.scheduler]
}
