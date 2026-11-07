output "buckets" {
  value = { for layer, bucket in aws_s3_bucket.layer : layer => bucket.bucket }
}

output "athena_workgroup" {
  value = aws_athena_workgroup.datalake.name
}

output "role_arns" {
  value = {
    ingest    = aws_iam_role.ingest.arn
    transform = aws_iam_role.transform.arn
    analyst   = aws_iam_role.analyst.arn
  }
}

output "state_machine_arn" {
  value = aws_sfn_state_machine.pipeline.arn
}

output "lambda_functions" {
  value = { for nome, funcao in aws_lambda_function.pipeline : nome => funcao.function_name }
}

output "glue_databases" {
  value = { for camada, banco in aws_glue_catalog_database.camada : camada => banco.name }
}

output "glue_job_name" {
  value = aws_glue_job.vendas_silver.name
}
