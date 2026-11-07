# 0006. Job Glue no Terraform e no pipeline

- Papel: platform-engineer
- Fase do README: 4

## Objetivo
Publicar o job da tarefa 0005 como recurso Glue e executá-lo na Step Functions, depois das tabelas pequenas, sem custo fixo e sem nenhuma chamada à AWS nesta tarefa.

## Escopo
- `infra/terraform/glue.tf`, `infra/terraform/lambda.tf` (só o `excludes`, se necessário), `infra/terraform/stepfunctions.tf`, `infra/terraform/pipeline.asl.json`, `infra/terraform/iam.tf` e `infra/terraform/outputs.tf`
- `tests/test_terraform_fase3.py` e `tests/test_pipeline_asl.py`
- `README.md`: seção de como rodar o pipeline e tabela de status
- Esta tarefa é do arquiteto: não a altere

## Fora do escopo
- `src/`. Se o código precisar mudar, relate.
- `terraform apply`, `destroy` e `plan`.
- dbt, gold e CI.

## Contratos

### Artefatos
- O zip do `archive_file` existente vai para `s3://<raw>/_artefatos/glue/datalake.zip`, e `src/glue_jobs/vendas_silver.py` para `s3://<raw>/_artefatos/glue/vendas_silver.py`, com `aws_s3_object` e `source_hash`. O `aws_s3_object` usa SSE-S3 do bucket.
- O nome das duas tabelas não muda: esse prefixo não colide com `adventureworks/` nem `bcb/`.

### Job
`aws_glue_job` `${var.project}-vendas-silver`:
- `glue_version = "5.0"`, `worker_type = "G.1X"`, `number_of_workers = 2`, `timeout = 10` minutos, `max_retries = 0`, `execution_class = "STANDARD"`.
- `execution_property { max_concurrent_runs = 2 }`.
- `command`: `name = "glueetl"`, `python_version = "3"` e `script_location` no objeto acima.
- Role: `transform`, a existente.
- `default_arguments`: `--job-language=python`, `--job-bookmark-option=job-bookmark-disable`, `--extra-py-files` com o zip, `--BUCKET_RAW`, `--BUCKET_SILVER` e `--GLUE_DATABASE_SILVER`.
- Sem `--enable-metrics`, sem Spark UI, sem autoscaling, sem conexão, sem VPC, sem `aws_glue_trigger`.

Custo estimado: 2 DPU, cobrança mínima de 1 minuto, US$ 0,44 por DPU-hora: cerca de US$ 0,015 por tabela e US$ 0,03 por execução do pipeline. Registre isso no README. Os logs do Glue vão para os grupos padrão `/aws-glue/jobs/*`, que o Terraform não cria, porque eles podem já existir na conta e quebrar o `apply`. O README avisa que esses grupos sobram depois do `terraform destroy`.

### Step Functions
Depois de `TransformarPtax`, um novo `Map` `TransformarVendas`, com `MaxConcurrency` 2, as duas tabelas de `TABELAS_SPARK`, `ResultPath: null`, chamando `arn:aws:states:::glue:startJobRun.sync` com:
```json
{"JobName": "<job>", "Arguments": {"--TABELA.$": "$.tabela", "--LOAD_DATE.$": "$.load_date"}}
```
- `Retry` em `Glue.ConcurrentRunsExceededException` e `Glue.ThrottlingException`: 3 tentativas, intervalo de 30 s, fator 2.
- A falha do próprio job (`States.TaskFailed`) não é repetida e falha a execução.
- Nenhum `Catch`.
- `TimeoutSeconds` de 900 no estado.

### Janela do PTAX
A janela padrão de 30 dias não alcança os pedidos, de 2022 a 2025, e o ambiente é recriado do zero. Por isso, o `Map` `IngerirMoedas` passa a enviar sempre `"data_inicial": "2022-01-01"` e `"data_final.$": "$.load_date"`. São cerca de 1 MB por moeda, e `src/` não muda. `tests/test_pipeline_asl.py` confere esses dois campos.

### IAM
Role da Step Functions acrescenta só no job: `glue:StartJobRun`, `glue:GetJobRun`, `glue:GetJobRuns` e `glue:BatchStopJobRun`. A integração `.sync` em Glue usa consulta periódica e não precisa de regra do EventBridge. Confirme isso na documentação oficial. A role `transform` não ganha ações, a não ser que uma falta seja comprovada: confira que ela lê `_artefatos/` e que grava, lê, lista e apaga em `_tmp/` e `_quarentena/` da silver. Se precisar de `glue:GetJob` ou similar, a `AWSGlueServiceRole` já cobre.

A role `ingest` hoje grava em toda a raw, o que inclui `_artefatos/`, com o código que roda na role `transform`. Por isso, `s3:PutObject` e `s3:AbortMultipartUpload` da `ingest` ficam restritos a `${local.raw_arn}/adventureworks/*` e `${local.raw_arn}/bcb/*`, os dois únicos prefixos que a ingestão usa.

### Testes
- `tests/test_terraform_fase3.py`: a role `ingest` não tem `raw/*` nas ações de escrita.
- `tests/test_pipeline_asl.py`: o `Map` de vendas tem exatamente `TABELAS_SPARK`, vem depois de `TransformarPtax` e o último estado é ele. Nenhum estado Glue repete `States.TaskFailed` ou `States.ALL`.
- `tests/test_terraform_fase3.py`: as asserções do job acima, ausência de `aws_glue_trigger` e o IAM da Step Functions restrito ao job.

### Saídas
Acrescentar `glue_job_name`.

## Critérios de aceitação
1. `terraform fmt -check -recursive infra/terraform` termina com código 0.
2. `terraform -chdir=infra/terraform init -backend=false` termina com código 0, e `terraform -chdir=infra/terraform validate` passa.
3. `.venv/Scripts/python -m pytest` passa, com as novas asserções.
4. `git grep -nE "aws_glue_crawler|aws_glue_trigger|aws_nat_gateway|aws_kms_key|aws_vpc\b" infra/terraform` não encontra nada.
5. `git diff --name-only main...HEAD` lista só arquivos do escopo, mais a tarefa, no commit do arquiteto. `git status --short` termina vazio.
6. O relatório declara que nenhum comando alterou recursos na AWS e lista o que só o primeiro `apply` verifica.
