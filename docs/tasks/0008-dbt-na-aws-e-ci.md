# 0008. dbt na AWS e CI no GitHub Actions

- Papel: platform-engineer
- Fase do README: 4

## Objetivo
Dar ao dbt um workgroup e uma role próprios e ter o CI dos testes e o workflow manual que roda a gold no Athena pelo GitHub Actions, com OIDC e sem credenciais guardadas, sem nenhuma chamada à AWS nesta tarefa.

## Escopo
- `infra/terraform/`: `athena.tf`, `iam.tf`, `variables.tf` e `outputs.tf`
- `.github/workflows/ci.yml` e `.github/workflows/dbt-gold.yml`
- `tests/test_terraform_dbt.py` e `tests/test_workflows.py`
- `tests/conftest.py`: remover `AWS_ENDPOINT_URL`, para os testes não dependerem do ambiente
- `README.md`: seção "Gold com dbt" e tabela de status
- Esta tarefa é do arquiteto: não a altere

## Fora do escopo
- `terraform apply`, `destroy` e `plan`.
- Criar o repositório remoto, fazer push ou configurar o GitHub.
- `dbt/`, `src/`, Superset e Redshift.
- Agendar a gold: o ambiente é destruído a cada sessão.

## Contratos

### Workgroup do dbt
`aws_athena_workgroup` `${var.project}-dbt`, igual ao atual, exceto por `enforce_workgroup_configuration = false`. Motivo: com a imposição, o `dbt-athena` omite o `external_location` do CTAS, e as tabelas iriam para o bucket de resultados, que expira em 7 dias. O workgroup mantém `bytes_scanned_cutoff_per_query` com a mesma variável e o resultado em `s3://<athena-results>/dbt/`. Confirme na documentação oficial se o limite por consulta continua valendo sem a imposição, e relate o que encontrou. O workgroup atual não muda.

### Role `dbt`
`${var.project}-dbt`. Confiança: a conta, como a `analyst`, e, se `github_repository` estiver definido, o provedor OIDC abaixo. Permissões, sem curinga fora destes prefixos:
- Athena: `GetWorkGroup`, `StartQueryExecution`, `StopQueryExecution`, `GetQueryExecution` e `GetQueryResults`, só no workgroup do dbt.
- Glue: `glue_read_actions` no catálogo e nos bancos silver e gold; `CreateTable`, `UpdateTable`, `DeleteTable`, `BatchDeletePartition` e `DeletePartition` só no catálogo, exigido pelo IAM do Glue, no banco gold e em suas tabelas. Sem `CreateDatabase`, porque o banco já existe. Se o `dbt-athena` instalado em `.venv-dbt` exigir, relate.
- S3: `ListBucket` e `GetBucketLocation` em silver, gold e resultados; `GetObject` na silver, com `Deny` em `_quarentena/*`; `GetObject`, `PutObject`, `DeleteObject` e `AbortMultipartUpload` na gold; `GetObject`, `PutObject` e `AbortMultipartUpload` em `<athena-results>/dbt/*`.

### OIDC
Variável `github_repository`, no formato `dono/repo`, com padrão `null` e validação do formato. Sem ela, nada de OIDC é criado, e a role continua utilizável pela conta. Com ela:
- `aws_iam_openid_connect_provider` para `token.actions.githubusercontent.com`, com `client_id_list = ["sts.amazonaws.com"]`.
- A confiança exige `aud = sts.amazonaws.com` e `sub = repo:<dono/repo>:ref:refs/heads/main`. Nada de `*` no `sub`.
- O README avisa que só existe um provedor desse tipo por conta, e como importá-lo se já existir.

### Saídas
`dbt_role_arn`, `dbt_workgroup`, `dbt_s3_staging_dir` e `dbt_s3_data_dir`, que apontam para `s3://<gold>/`. Use os nomes das variáveis de `dbt/profiles.yml`, sem alterar esse arquivo.

### CI
`.github/workflows/ci.yml`, em `push` e `pull_request`:
- `permissions: contents: read`, sem nenhum segredo e sem acesso à AWS.
- Job de testes: Python 3.12, instala `requirements-dev.txt` e roda `pytest`.
- Job do Terraform: 1.6.0, `fmt -check -recursive`, `init -backend=false` e `validate`.
- Job do dbt: cria `.venv` e `.venv-dbt` e roda `scripts/testar-dbt-local.sh`.
- O teste do Spark fica de fora, porque a imagem tem 12 GB. Registre isso no README.
- Toda action é fixada por SHA de commit completo, com a versão em comentário. Consulte os SHAs na API do GitHub.

### Gold
`.github/workflows/dbt-gold.yml`:
- Só `workflow_dispatch`, com `permissions: id-token: write` e `contents: read`.
- Restrito à branch `main`: falha se `github.ref` for outra.
- Usa `aws-actions/configure-aws-credentials` com `role-to-assume` vindo de `vars.AWS_DBT_ROLE_ARN`, `aws-region: us-east-1` e sessão de no máximo 1 hora.
- Variáveis `vars.*` para as de `dbt/profiles.yml`. Nenhum segredo.
- Roda `dbt build --target athena` a partir da raiz, com `timeout-minutes: 30`.

### README
A seção "Gold com dbt" explica as saídas, as variáveis do repositório, como rodar o workflow e como rodar da máquina assumindo a role. A tabela de status: a fase 4 passa a "Spark e dbt escritos, ainda não aplicados; Superset a fazer".

## Critérios de aceitação
1. `terraform fmt -check -recursive infra/terraform` termina com código 0.
2. `terraform -chdir=infra/terraform init -backend=false` termina com código 0, e `terraform -chdir=infra/terraform validate` passa.
3. `.venv/Scripts/python -m pytest` passa, inclusive com `AWS_ENDPOINT_URL` definido no ambiente: mostre as duas execuções.
4. `tests/test_terraform_dbt.py` confere: workgroup sem imposição e com o limite; role sem `*` em ação; `Deny` da quarentena; escrita do Glue só no banco gold; OIDC condicionado a `github_repository`; `sub` exato, sem curinga.
5. `tests/test_workflows.py` confere, com YAML real: todas as actions fixadas por SHA de 40 caracteres; `ci.yml` sem `id-token`, sem `secrets.` e com `contents: read`; `dbt-gold.yml` só com `workflow_dispatch` e o bloqueio fora da `main`; nenhum `secrets.` nos dois.
6. `git grep -nE "aws_glue_crawler|aws_nat_gateway|aws_kms_key|aws_vpc\b|AKIA" infra/terraform .github` não encontra nada.
7. `git diff --name-only main...HEAD` lista só arquivos do escopo, mais a tarefa, no commit do arquiteto. `git status --short` termina vazio.
8. O relatório declara que nenhum comando alterou recursos na AWS e lista o que só o primeiro `apply` e a primeira execução no GitHub verificam.
