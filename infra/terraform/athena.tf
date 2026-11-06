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
