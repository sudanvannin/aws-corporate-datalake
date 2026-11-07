# 0004. Terraform da fase 3

- Papel: platform-engineer
- Fase do README: 3

## Objetivo
Ter o Terraform que publica as Lambdas de ingestão e de transformação, o pipeline na Step Functions, o agendamento desligado e os bancos do catálogo, pronto para o usuário aplicar, sem nenhuma chamada à AWS nesta tarefa.

## Escopo
- `infra/terraform/`: novos `lambda.tf`, `stepfunctions.tf`, `scheduler.tf`, `glue.tf` e `pipeline.asl.json`; alterações em `iam.tf`, `variables.tf`, `outputs.tf`, `versions.tf` e `.terraform.lock.hcl`
- `tests/test_terraform_fase3.py` e `tests/test_pipeline_asl.py`
- `requirements-dev.txt`: acrescentar `python-hcl2`, com versão fixada
- `.gitignore`: acrescentar a pasta do zip gerado
- `README.md`: a linha da fase 3 na tabela de status e uma seção de como rodar o pipeline
- Esta tarefa é do arquiteto: não a altere

## Fora do escopo
- `terraform apply`, `terraform destroy` e `terraform plan` com credenciais reais.
- Alterar `src/datalake/`. Se o código precisar mudar, relate.
- Job Glue Spark, `SalesOrderHeader` e `SalesOrderDetail` na silver.
- Gold, dbt, CI, alarmes e VPC.

## Contratos

### Lambdas
Mesmo pacote nas duas: `archive_file` zipa `src/` na raiz do zip, sem `__pycache__`, em uma pasta ignorada pelo Git. Runtime `python3.12`, arquitetura `x86_64`, sem VPC. Grupos de log criados pelo Terraform, com retenção de 7 dias.

| Função | Handler | Role | Memória | Timeout | Ambiente | Layer |
|---|---|---|---|---|---|---|
| `${var.project}-ingestao` | `datalake.ingestao.handler` | `ingest` | 256 MB | 120 s | `BUCKET_RAW` | nenhuma |
| `${var.project}-transformacao` | `datalake.transformacao.handler` | `transform` | 1024 MB | 300 s | `BUCKET_RAW`, `BUCKET_SILVER`, `GLUE_DATABASE_SILVER` | variável |

A variável `pandas_layer_arn` tem como padrão `arn:aws:lambda:us-east-1:336392948345:layer:AWSSDKPandas-Python312:32`. Ela é a fonte do `pyarrow` em produção.

### Catálogo
Bancos `aws_glue_catalog_database`: `${local.db_prefix}_silver` e `${local.db_prefix}_gold`. Sem `aws_glue_crawler`, sem tabelas no Terraform: quem registra é a Lambda.

### Step Functions
Máquina `${var.project}-pipeline`, tipo `STANDARD`, sem logging. Definição em `pipeline.asl.json`, usando JSONPath e `templatefile` para os ARNs. Entrada opcional: `{"load_date": "AAAA-MM-DD"}`. Sem ela, o `load_date` é a data UTC de `$$.Execution.StartTime`. Reexecutar com o mesmo `load_date` reprocessa essa carga.

Ordem:
1. Definir o `load_date`.
2. `Map` da ingestão das 23 tabelas, com `MaxConcurrency` 4 e evento `{"fonte":"adventureworks","tabela":...,"load_date":...}`.
3. `Map` da ingestão de `USD` e `EUR`, com evento `{"fonte":"bcb_ptax","moeda":...,"load_date":...}`.
4. `Map` da transformação das 21 tabelas pequenas, com `MaxConcurrency` 4.
5. Transformação do PTAX, com evento `{"fonte":"bcb_ptax"}`.

Regras:
- Nova tentativa em `ErroTransitorio`, `Lambda.ServiceException`, `Lambda.AWSLambdaException`, `Lambda.SdkClientException` e `Lambda.TooManyRequestsException`: 3 tentativas, intervalo de 5 s, fator 2.
- `ErroPermanente` não é repetido e falha a execução, assim como qualquer erro não listado. Nenhum `Catch` que esconda falha.
- `ResultPath: null` nos `Map`s, para o estado não crescer.

### Agendamento
`aws_scheduler_schedule` `${var.project}-pipeline`, com `cron(0 6 * * ? *)` no fuso `America/Sao_Paulo`, sem janela flexível. Variável `pipeline_schedule_state`, com padrão `DISABLED` e validação de `ENABLED` ou `DISABLED`. O ambiente é destruído a cada sessão, então o padrão é não rodar sozinho.

### IAM
- Role nova para a Step Functions: só `lambda:InvokeFunction` nas duas funções.
- Role nova para o Scheduler: só `states:StartExecution` na máquina.
- Role `analyst`: `Deny` explícito de `s3:GetObject` em `${local.silver_arn}/_quarentena/*`, exigido pelo ADR 0001.
- Roles `ingest` e `transform` existentes não ganham ações, a não ser que uma falta seja comprovada. A transformação usa `s3:ListBucket` na raw, `s3:GetObject` na raw, `s3:PutObject` e `s3:DeleteObject` na silver, e `glue:GetTable`, `glue:CreateTable` e `glue:UpdateTable`.

### Saídas
Acrescentar `state_machine_arn`, `lambda_functions` e `glue_databases`.

### Testes sem AWS
O Terraform instalado é o 1.6.0, sem `mock_provider`, e não há credenciais. Por isso, `tests/test_terraform_fase3.py` lê os arquivos `.tf` com `python-hcl2` e confere o que está declarado. Isso não avalia um plano: o relatório precisa listar o que continua sem verificação. `required_version` continua `>= 1.6.0`. Não baixe outro binário do Terraform nem use imagem Docker do Terraform.

### README
A linha da fase 3 passa para "Código e Terraform escritos, ainda não aplicados". A nova seção mostra os comandos que **o usuário** vai rodar depois do `apply`: iniciar uma execução com `aws stepfunctions start-execution` e consultar no Athena uma tabela como `financas_currency`, usando o workgroup e o banco. Avisa que `terraform destroy` apaga tudo e que o pipeline baixa cerca de 45 MB da origem por execução.

## Critérios de aceitação
1. `terraform fmt -check -recursive infra/terraform` termina com código 0.
2. `terraform -chdir=infra/terraform init -backend=false` termina com código 0, e `terraform -chdir=infra/terraform validate` passa.
3. `.venv/Scripts/python -m pytest tests/test_terraform_fase3.py` passa, com asserções sobre: estado `DISABLED` por padrão, função de transformação com a layer, função de ingestão sem layer, runtime `python3.12`, retenção de 7 dias, `Deny` do `analyst` em `_quarentena/*`, ausência de `vpc_config` e os nomes dos bancos.
4. `git grep -nE "aws_glue_crawler|aws_nat_gateway|aws_kms_key|aws_vpc\b" infra/terraform` não encontra nada.
5. `.venv/Scripts/python -m pytest` passa. `tests/test_pipeline_asl.py` confere que a definição é JSON válido, que os estados têm as tabelas iguais às de `datalake.fontes.TABELAS`, que a transformação exclui exatamente `datalake.contratos.TABELAS_SPARK`, que as moedas são iguais a `datalake.fontes.MOEDAS`, que `ErroPermanente` não está em nenhum `Retry` e que `ErroTransitorio` está em todos os estados que chamam Lambda.
6. Um teste monta, em memória, um zip com a raiz e o `excludes` declarados no `archive_file`, contendo `datalake/ingestao.py` e `datalake/transformacao.py` na raiz certa e nenhum `__pycache__`. O `archive_file` só gera o arquivo em `plan` ou `apply`, e o `AGENTS.md` reserva o `plan` às credenciais do usuário. Por isso, a listagem do arquivo real, `python -m zipfile -l infra/terraform/.build/lambda.zip`, fica para depois do primeiro `terraform plan`.
7. `.terraform.lock.hcl` tem hashes de `windows_amd64` e `linux_amd64` para todos os providers.
8. `git diff --name-only main...HEAD` lista só arquivos do escopo, mais a tarefa, no commit do arquiteto. `git status --short` termina vazio.
9. O relatório declara que nenhum comando alterou recursos na AWS e lista o que só pode ser verificado no primeiro `apply`, como a sintaxe da ASL no serviço e o acesso à layer.
