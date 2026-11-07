# Data lake corporativo na AWS

Data lake em arquitetura medalhão, com S3, Lambda, Glue, Athena e Redshift, feito para custar centavos.

Os dados vêm do AdventureWorks (vendas, compras, produção, RH e finanças) e do câmbio do Banco Central.

```text
AdventureWorks (CSV)   API Banco Central
          \               /
   Scheduler -> Step Functions -> Lambda de ingestão
                     |
              S3 raw   (arquivo original, por data de carga)
                     |
       Lambda (tabelas pequenas) | Glue Spark (vendas)
                     |
              S3 silver (Parquet tipado e sem duplicatas)
                     |
       dbt + Athena (executado pelo GitHub Actions)
                     |
              S3 gold  (modelo estrela por domínio)
                /                 \
       Athena + Superset     Redshift (só na demonstração)
```

## Status

| Fase | Conteúdo | Situação |
|---|---|---|
| 1 | Buckets, workgroup do Athena, orçamento e roles | Terraform escrito, ainda não aplicado |
| 2 | Desenvolvimento local (Glue no Docker, Lambda com SAM) | Ambiente local pronto |
| 3 | Ingestão, Parquet, catálogo e Athena | Código e Terraform escritos, ainda não aplicados |
| 4 | Job Spark, modelos dbt e Superset | Job Spark escrito e no Terraform, ainda não aplicado. dbt e Superset a fazer |
| 5 | Redshift, demonstração e remoção de tudo | A fazer |

## Como aplicar a fase 1

Não use credenciais do root. Use um usuário IAM com credenciais temporárias.

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform plan
terraform apply
```

Para apagar tudo ao final de uma sessão na AWS:

```bash
terraform destroy
```

O state fica local nesta fase e não vai para o Git.

## Como rodar o pipeline

Depois do `terraform apply`, inicie uma execução em `infra/terraform`. Sem `load_date`, o pipeline usa a data UTC do início da execução. Repetir o mesmo `load_date` reprocessa essa carga.

```bash
aws stepfunctions start-execution \
  --state-machine-arn "$(terraform output -raw state_machine_arn)"

# Ou com uma data de carga definida
aws stepfunctions start-execution \
  --state-machine-arn "$(terraform output -raw state_machine_arn)" \
  --input '{"load_date": "2026-11-07"}'
```

Cada execução baixa cerca de 47 MB da origem, dos quais cerca de 1 MB por moeda vem do histórico do PTAX desde 2022. Por causa desse início fixo, um `load_date` anterior a 2022-01-01 faz a execução falhar. O agendamento diário começa desligado: para ligá-lo, use `pipeline_schedule_state = "ENABLED"`.

Depois das tabelas pequenas, o pipeline roda o job Glue de `SalesOrderHeader` e `SalesOrderDetail`. O job usa 2 DPU, com cobrança mínima de 1 minuto, a US$ 0,44 por DPU-hora: cerca de US$ 0,015 por tabela e US$ 0,03 por execução do pipeline.

Quando a execução terminar, consulte uma tabela no Athena. O banco abaixo usa o valor padrão de `project`, e a consulta devolve um `QueryExecutionId`.

```bash
aws athena start-query-execution \
  --work-group "$(terraform output -raw athena_workgroup)" \
  --query-execution-context Database=corp_datalake_silver \
  --query-string "SELECT * FROM financas_currency LIMIT 10"

aws athena get-query-results --query-execution-id <QueryExecutionId>
```

`terraform destroy` apaga tudo, inclusive os dados dos buckets. Para ter os dados de novo, aplique e rode o pipeline outra vez.

A exceção são os logs do job Glue: eles vão para os grupos padrão `/aws-glue/jobs/*`, que o Terraform não cria e que sobram depois do `terraform destroy`. Apague esses grupos à mão, se quiser.

## Desenvolvimento local

Testes e smoke tests rodam sem chamar a AWS real e sem usar credenciais do host.

Pré-requisitos: Docker, com o daemon ligado, e Python 3.12.

Crie os dois venvs. O SAM fica em um venv próprio porque restringe as versões de `boto3` e pode conflitar com o moto.

```bash
python -m venv .venv
python -m venv .venv-sam

# Git Bash no Windows
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv-sam/Scripts/python -m pip install -r requirements-sam.txt

# Linux
.venv/bin/python -m pip install -r requirements-dev.txt
.venv-sam/bin/python -m pip install -r requirements-sam.txt
```

No WSL, crie os venvs no próprio Linux, porque `scripts/smoke-local.sh` recusa os do Windows.

Rode os smoke tests: pytest, Spark no container do Glue e Lambda com `sam local invoke`.

```bash
scripts/smoke-local.sh
```

O template de `local/sam/` existe só para execução local. Não faça deploy dele.

## Regras de custo

- Usar só `us-east-1`.
- Não usar crawler agendado, NAT Gateway nem chave KMS própria.
- Manter o limite por consulta no workgroup do Athena. Consultas canceladas pelo limite ainda são cobradas.
- Fixar o Redshift Serverless em 4 RPU, porque o padrão é 128.
- Apagar o Redshift no mesmo dia da demonstração.
- Lembrar que o alerta de orçamento só avisa: ele não bloqueia gastos.
