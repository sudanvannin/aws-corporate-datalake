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

output "dbt_role_arn" {
  value = aws_iam_role.dbt.arn
}

output "dbt_workgroup" {
  value = aws_athena_workgroup.dbt.name
}

output "dbt_s3_staging_dir" {
  value = aws_athena_workgroup.dbt.configuration[0].result_configuration[0].output_location
}

output "dbt_s3_data_dir" {
  value = "s3://${aws_s3_bucket.layer["gold"].bucket}/"
}

output "redshift_workgroup" {
  value = one(aws_redshiftserverless_workgroup.demo[*].workgroup_name)
}

output "redshift_database" {
  value = one(aws_redshiftserverless_namespace.demo[*].db_name)
}

output "redshift_admin_secret_arn" {
  value = one(aws_redshiftserverless_namespace.demo[*].admin_password_secret_arn)
}
