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
| 2 | Desenvolvimento local (Glue no Docker, Lambda com SAM) | A fazer |
| 3 | Ingestão, Parquet, catálogo e Athena | A fazer |
| 4 | Job Spark, modelos dbt e Superset | A fazer |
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

## Regras de custo

- Usar só `us-east-1`.
- Não usar crawler agendado, NAT Gateway nem chave KMS própria.
- Manter o limite por consulta no workgroup do Athena. Consultas canceladas pelo limite ainda são cobradas.
- Fixar o Redshift Serverless em 4 RPU, porque o padrão é 128.
- Apagar o Redshift no mesmo dia da demonstração.
- Lembrar que o alerta de orçamento só avisa: ele não bloqueia gastos.
