resource "aws_athena_workgroup" "datalake" {
  name          = var.project
  force_destroy = true

  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = false
    bytes_scanned_cutoff_per_query     = var.athena_query_limit_mb * 1024 * 1024

    result_configuration {
      output_location = "s3://${aws_s3_bucket.layer["athena-results"].bucket}/"

      encryption_configuration {
        encryption_option = "SSE_S3"
      }
    }
  }
}

# Sem imposição, porque com ela o dbt-athena omite o external_location do CTAS, e as tabelas
# iriam para o bucket de resultados, que expira em 7 dias. O limite por consulta continua.
resource "aws_athena_workgroup" "dbt" {
  name          = "${var.project}-dbt"
  force_destroy = true

  configuration {
    enforce_workgroup_configuration    = false
    publish_cloudwatch_metrics_enabled = false
    bytes_scanned_cutoff_per_query     = var.athena_query_limit_mb * 1024 * 1024

    result_configuration {
      output_location = "s3://${aws_s3_bucket.layer["athena-results"].bucket}/dbt/"

      encryption_configuration {
        encryption_option = "SSE_S3"
      }
    }
  }
}
