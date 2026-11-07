resource "aws_sfn_state_machine" "pipeline" {
  name     = "${var.project}-pipeline"
  type     = "STANDARD"
  role_arn = aws_iam_role.pipeline.arn

  definition = templatefile("${path.module}/pipeline.asl.json", {
    ingestao_arn      = aws_lambda_function.pipeline["ingestao"].arn
    transformacao_arn = aws_lambda_function.pipeline["transformacao"].arn
    glue_job_name     = aws_glue_job.vendas_silver.name
  })

  depends_on = [aws_iam_role_policy.pipeline]
}
