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
