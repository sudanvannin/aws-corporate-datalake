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

## Gold com dbt

O projeto fica em `dbt/` e tem o modelo estrela por domínio. O dbt usa um venv próprio porque o `dbt-athena` restringe as versões de `boto3`. O `.venv` da seção anterior também é necessário: é ele que gera a silver local.

```bash
python -m venv .venv-dbt

# Git Bash no Windows
.venv-dbt/Scripts/python -m pip install -r requirements-dbt.txt

# Linux
.venv-dbt/bin/python -m pip install -r requirements-dbt.txt
```

Para testar localmente, sem Docker e sem chamar a AWS:

```bash
scripts/testar-dbt-local.sh
```

O script funciona de qualquer diretório do repositório e faz o seguinte:

1. Baixa as 23 tabelas e o PTAX para `data/raw/`, se ainda não estiverem lá, e gera `data/silver/` com as regras reais da silver.
2. Roda `dbt build --target local`, em DuckDB, sobre os dados reais.
3. Compila o projeto para o Athena, com credenciais falsas e um endpoint que não aceita conexão.
4. Valida todo o SQL compilado com o `sqlglot`.
5. Imprime `DBT_LOCAL_OK` e as contagens das tabelas de fatos.

Para rodar o dbt à mão no target `local`, fique na raiz do repositório, porque os caminhos `data/...` são relativos ao diretório de execução.

Para rodar no Athena, é preciso ter feito o `terraform apply`, rodado o pipeline e ter credenciais de uma role com acesso à silver e à gold. Use um workgroup que não imponha o local dos resultados: o workgroup `athena_workgroup` impõe, e as tabelas não iriam para o bucket gold. Rode da raiz do repositório:

```bash
export DBT_ATHENA_WORK_GROUP=<workgroup do dbt>
export DBT_ATHENA_S3_STAGING_DIR=s3://<bucket athena-results>/dbt/
export DBT_ATHENA_S3_DATA_DIR=s3://<bucket gold>/

# Opcional: o padrão é corp_datalake_silver
export DBT_SILVER_SCHEMA=<banco da silver>

# No Linux, use .venv-dbt/bin/dbt
.venv-dbt/Scripts/dbt build --project-dir dbt --profiles-dir dbt --target athena
```

Os nomes dos buckets e dos bancos saem de `terraform output buckets` e `terraform output glue_databases`.

## Regras de custo

- Usar só `us-east-1`.
- Não usar crawler agendado, NAT Gateway nem chave KMS própria.
- Manter o limite por consulta no workgroup do Athena. Consultas canceladas pelo limite ainda são cobradas.
- Fixar o Redshift Serverless em 4 RPU, porque o padrão é 128.
- Apagar o Redshift no mesmo dia da demonstração.
- Lembrar que o alerta de orçamento só avisa: ele não bloqueia gastos.
