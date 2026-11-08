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
| 4 | Job Spark, modelos dbt e Superset | Spark e dbt escritos, ainda não aplicados; Superset local pronto, sem conexão real ao Athena |
| 5 | Redshift, demonstração e remoção de tudo | Terraform e scripts escritos, ainda não aplicados |

Nada foi aplicado na AWS ainda. Para a primeira execução, siga [`docs/primeira-execucao.md`](docs/primeira-execucao.md): ele traz a ordem dos passos, os valores esperados e o que só a AWS confirma.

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
  --query-string "SELECT * FROM adventureworks_currency LIMIT 10"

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

## Commits

As mensagens seguem Conventional Commits, com tipo e escopo de uma lista fechada e a descrição em português, no imperativo, começando com minúscula e sem ponto final. A primeira linha tem no máximo 72 caracteres, por exemplo `feat(ingestao): adiciona a Lambda de ingestão na raw`. A regra completa está em [Mensagens de commit, no `AGENTS.md`](AGENTS.md#mensagens-de-commit). Os commits anteriores a `ccb619a` ficam como estão.

O job `commits` do CI confere cada push e pull request. Para conferir localmente, antes de abrir o pull request:

```bash
scripts/verificar-commits.sh main..HEAD
```

O hook `commit-msg`, opcional, recusa a mensagem antes de criar o commit. Ele não vem ativado. Para ativar neste clone:

```bash
git config core.hooksPath .githooks
```

Para desativar, rode `git config --unset core.hooksPath`. Merges, reverts e os commits `fixup!` e `squash!` que o Git gera passam pela verificação.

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

### Saídas do Terraform

O dbt tem um workgroup e uma role próprios. Os dois existem depois do `terraform apply`, e a gold só tem o que construir depois de o pipeline rodar.

| Saída | O que é | Variável do dbt |
|---|---|---|
| `dbt_role_arn` | Role que lê a silver e reconstrói a gold | `AWS_DBT_ROLE_ARN`, só no GitHub |
| `dbt_workgroup` | Workgroup do dbt | `DBT_ATHENA_WORK_GROUP` |
| `dbt_s3_staging_dir` | `s3://<bucket athena-results>/dbt/` | `DBT_ATHENA_S3_STAGING_DIR` |
| `dbt_s3_data_dir` | `s3://<bucket gold>/` | `DBT_ATHENA_S3_DATA_DIR` |

O workgroup `athena_workgroup` impõe o local dos resultados. Com essa imposição, o `dbt-athena` omite o `external_location` do CTAS, e as tabelas iriam para o bucket de resultados, que expira em 7 dias. Por isso o workgroup do dbt não impõe esse local, e a role limita onde o dbt pode escrever. O limite por consulta é o mesmo, vindo de `athena_query_limit_mb`.

O banco da gold está fixo em `dbt/profiles.yml`, e o padrão da silver, em `dbt/models/fontes.yml`. Se você mudar `project`, a gold precisa de ajuste em `dbt/profiles.yml`, e a silver, de `DBT_SILVER_SCHEMA`. Os nomes dos bancos saem de `terraform output glue_databases`.

### Rodar pelo GitHub Actions

O workflow `dbt-gold` assume a role por OIDC, sem credenciais guardadas. Ele só é iniciado à mão, porque o ambiente é destruído a cada sessão, e só roda na branch `main`.

1. Defina o repositório, no formato `dono/repo`, em `terraform.tfvars`, e aplique. Sem `github_repository`, nada de OIDC é criado, e a role continua utilizável pela conta.

   ```hcl
   github_repository = "dono/repo"
   ```

2. Crie as variáveis do repositório em Settings > Secrets and variables > Actions > Variables. Nenhuma delas é segredo.

   | Variável | Valor |
   |---|---|
   | `AWS_DBT_ROLE_ARN` | `terraform output -raw dbt_role_arn` |
   | `DBT_ATHENA_WORK_GROUP` | `terraform output -raw dbt_workgroup` |
   | `DBT_ATHENA_S3_STAGING_DIR` | `terraform output -raw dbt_s3_staging_dir` |
   | `DBT_ATHENA_S3_DATA_DIR` | `terraform output -raw dbt_s3_data_dir` |
   | `DBT_SILVER_SCHEMA` | Opcional. O padrão é `corp_datalake_silver` |

3. Inicie o workflow em Actions > dbt gold > Run workflow, com a branch `main`, ou pela linha de comando:

   ```bash
   gh workflow run dbt-gold.yml --ref main
   ```

Só o branch `main` do repositório definido pode assumir a role. Não coloque um `environment` no job, porque ele muda o `sub` do token, e a role recusa.

Cada conta só tem um provedor OIDC para `token.actions.githubusercontent.com`. Se ele já existir, o `terraform apply` falha com `EntityAlreadyExists`. Nesse caso, importe-o antes de aplicar:

```bash
terraform import 'aws_iam_openid_connect_provider.github[0]' \
  "arn:aws:iam::<conta>:oidc-provider/token.actions.githubusercontent.com"
```

Depois de importado, o provedor passa a ser do Terraform, e o `terraform destroy` o apaga, mesmo que outro repositório da conta o use. Nesse caso, rode antes do destroy:

```bash
terraform state rm 'aws_iam_openid_connect_provider.github[0]'
```

### Rodar da máquina

Assuma a role com um perfil da AWS. O usuário do perfil de origem precisa ter permissão de `sts:AssumeRole` nessa role. Em `~/.aws/config`:

```ini
[profile datalake-dbt]
role_arn = <saída dbt_role_arn>
source_profile = <seu perfil>
region = us-east-1
```

Depois rode da raiz do repositório:

```bash
export AWS_PROFILE=datalake-dbt
export DBT_ATHENA_WORK_GROUP="$(terraform -chdir=infra/terraform output -raw dbt_workgroup)"
export DBT_ATHENA_S3_STAGING_DIR="$(terraform -chdir=infra/terraform output -raw dbt_s3_staging_dir)"
export DBT_ATHENA_S3_DATA_DIR="$(terraform -chdir=infra/terraform output -raw dbt_s3_data_dir)"

# Opcional: o padrão é corp_datalake_silver
export DBT_SILVER_SCHEMA=<banco da silver>

# No Linux, use .venv-dbt/bin/dbt
.venv-dbt/Scripts/dbt build --project-dir dbt --profiles-dir dbt --target athena
```

### CI

O workflow `ci` roda em todo `push` e `pull_request`, com `contents: read`, sem segredo e sem acesso à AWS. Ele tem três jobs: os testes com `pytest`; `fmt`, `init -backend=false` e `validate` do Terraform 1.6.0; e `scripts/testar-dbt-local.sh`, que baixa os dados da origem a cada execução.

O teste do Spark fica de fora, porque a imagem do Glue tem 12 GB. Rode `scripts/testar-spark-local.sh` na sua máquina.

## Superset local

O Superset roda só na sua máquina, em um container, porque na AWS seria um serviço com custo fixo. A porta fica em `127.0.0.1:8088`, e os metadados ficam em SQLite, em um volume nomeado. O dashboard `Vendas` vem dos YAMLs de `local/superset/dashboards/` e é importado a cada início do container.

Rode `scripts/testar-dbt-local.sh` antes, porque o Superset lê `data/dbt-local.duckdb` em somente leitura.

### Testar

```bash
scripts/testar-superset-local.sh
```

O script não precisa de nenhuma variável e não chama a AWS. Ele gera os segredos em memória, constrói a imagem, sobe o container e confere pela API o dashboard, os gráficos e a recusa de uma requisição sem autenticação. Depois, compara a soma de cada gráfico com `sum(valor_total_brl)` de `fct_vendas`, valida as definições derivadas para o Athena sem importá-las, imprime `SUPERSET_LOCAL_OK` e remove o container e o volume. A imagem fica no Docker, para a próxima execução aproveitar o cache.

O teste usa a porta 8088, então pare o seu Superset antes de rodá-lo.

### Usar com a gold local

Os dois segredos vêm do seu shell, e o compose falha se faltarem. Não os grave em arquivo.

```bash
export SUPERSET_SECRET_KEY="$(openssl rand -base64 42)"
read -rs -p "Senha do admin: " SUPERSET_ADMIN_PASSWORD
export SUPERSET_ADMIN_PASSWORD

docker compose -f local/superset/docker-compose.yml up -d --build
```

Espere `http://127.0.0.1:8088/health` responder, o que leva alguns minutos no primeiro início. Depois, entre em `http://127.0.0.1:8088` com o usuário `admin`. O painel está em `/superset/dashboard/vendas/`.

A senha e a chave ficam valendo para o volume. Para trocá-las, ou para recomeçar do zero, remova o volume:

```bash
docker compose -f local/superset/docker-compose.yml down --volumes
```

Para reconstruir a gold local, pare o container antes, com `docker compose -f local/superset/docker-compose.yml stop`, e suba de novo depois.

### Usar com o Athena

Depois do `terraform apply`, do pipeline e da gold, defina as duas variáveis e as credenciais temporárias da role `analyst`, e suba o container de novo. Use o workgroup principal, `athena_workgroup`, que impõe o local dos resultados e o limite por consulta.

Em `~/.aws/config`:

```ini
[profile datalake-analyst]
role_arn = <saída role_arns, chave analyst>
source_profile = <seu perfil>
region = us-east-1
```

Da raiz do repositório:

```bash
export ATHENA_WORK_GROUP="$(terraform -chdir=infra/terraform output -raw athena_workgroup)"
# O bucket vem de terraform output buckets, chave athena-results
export ATHENA_S3_STAGING_DIR="s3://<bucket athena-results>/"
eval "$(aws configure export-credentials --profile datalake-analyst --format env)"

docker compose -f local/superset/docker-compose.yml up -d
```

O compose não monta `~/.aws`: só as variáveis `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` e `AWS_SESSION_TOKEN` chegam ao container. A URL da conexão não tem credenciais.

Com as duas variáveis definidas, o início do container faz uma segunda importação, feita a partir dos mesmos YAMLs. Ela cria a conexão `gold_athena` e o dashboard `Vendas (Athena)`, em `/superset/dashboard/vendas-athena/`, ao lado do dashboard local.

- As credenciais expiram. Repita o `eval` e o `docker compose up -d`, que recria o container e mantém o volume.
- A conexão já criada não muda em uma nova importação. Se o workgroup ou o bucket mudar, remova o volume com `down --volumes`.
- Depois do `terraform destroy`, a conexão continua no volume, mas as consultas falham. Remova o volume, ou use só o dashboard local.

## Demonstração com Redshift

O Redshift Serverless só existe na demonstração, com `redshift_enabled = true`. Com o padrão, `false`, nenhum recurso dele é criado. A decisão está no [ADR 0002](docs/adr/0002-redshift-somente-na-demonstracao.md).

**Custo:** cada RPU-hora custa US$ 0,36 em `us-east-1`, com cobrança mínima de 60 segundos por uso. Em 4 RPU, isso dá US$ 1,44 por hora de uso. O limite de uso é de 2 RPU-hora por dia, com a ação `deactivate`, o que dá um gasto esperado perto de US$ 0,72 por dia. A senha fica no Secrets Manager, por menos de US$ 0,02 por dia, e o Spectrum cobra US$ 5 por TB lido.

**Travas:** a capacidade fica em 4 RPU, com `base_capacity = 4` e `max_capacity = 4`, e o limite de uso desliga o workgroup. Elas não garantem o valor acima:

- A AWS confere o limite de RPU-hora periodicamente, então o gasto pode passar um pouco do esperado.
- O alerta de orçamento só avisa: ele não bloqueia gastos.

Por isso, apagar no mesmo dia continua obrigatório.

**Para ligar**, em `infra/terraform`. A conta precisa ter a VPC padrão, com subnets em 3 zonas diferentes. Sem ela, o `apply` falha.

```bash
terraform apply -var redshift_enabled=true
terraform output redshift_workgroup
terraform output redshift_database
```

A documentação da AWS não informa o menor valor aceito em `max_capacity`. Se a AWS recusar 4, o `apply` falha sem criar o workgroup, mas o namespace, a role e o segredo podem já ter sido criados. Nesse caso, escolha entre desligar, como mostrado abaixo, e tentar um teto maior:

```bash
terraform apply -var redshift_enabled=true -var redshift_max_capacity=<n>
```

Essa escolha é sua, porque aumenta o custo: cada RPU-hora continua a US$ 0,36, e uma hora de uso em `<n>` RPU custa `<n>` x US$ 0,36, como US$ 2,88 em 8 RPU. O limite de 2 RPU-hora continua valendo, mas é consumido mais rápido, e o gasto que passa do limite entre duas conferências da AWS pode ser maior.

O workgroup não tem acesso público: o acesso é pela Data API ou pelo Query Editor v2. A saída `redshift_admin_secret_arn` aponta para o segredo com a senha, que é gerenciado pelo Redshift. Com a variável desligada, as três saídas são `null`.

**Para rodar a demonstração**, a partir da raiz do repositório e com a gold já criada na AWS. O script usa a AWS CLI v2, com as credenciais do seu shell:

```bash
export REDSHIFT_WORKGROUP="$(terraform -chdir=infra/terraform output -raw redshift_workgroup)"
export REDSHIFT_SECRET_ARN="$(terraform -chdir=infra/terraform output -raw redshift_admin_secret_arn)"
scripts/rodar-demo-redshift.sh
```

O script só chama a Data API, em `us-east-1`, e passa à API só o ARN do segredo: o valor da senha nunca é lido. Ele roda um comando por vez, primeiro [`carga.sql`](scripts/redshift/carga.sql), que cria o schema externo sobre a gold e as tabelas em `demo`, e depois [`consultas.sql`](scripts/redshift/consultas.sql), cujos resultados imprime. No fim, compara `count(*)` e `sum(valor_total_brl)` de `demo.fct_vendas` com os de `gold_externo.fct_vendas`. A carga recria as tabelas, então pode ser repetida. O script espera até 10 minutos por comando, e `REDSHIFT_LIMITE_SEGUNDOS` muda esse limite. O prazo é conferido depois de cada resposta da AWS, e uma resposta que chega depois dele também para o script, mesmo com o comando concluído. Cada chamada à CLI tem 10 segundos para conectar e 30 para ler, então o tempo real pode passar um pouco do limite, inclusive pelas novas tentativas da própria CLI.

| Código | Significado | O que fazer |
|---|---|---|
| 0 | Imprime `REDSHIFT_DEMO_OK`: as contagens e as somas são iguais | Desligar o Redshift |
| 1 | Um comando falhou ou passou do limite, ou a reconciliação divergiu. A mensagem diz qual e o script não segue para o próximo | Corrija e rode de novo. Se o limite foi excedido, a mensagem traz o comando para cancelar o que ainda estiver rodando |
| 2 | `REDSHIFT_WORKGROUP` ou `REDSHIFT_SECRET_ARN` ausente ou inválida. Nada foi executado | Defina-as como acima |

Em qualquer caso depois da validação, inclusive nas falhas, o script termina com o comando para desligar o Redshift.

**Custo de uma execução completa:** não há um valor exato, porque a AWS cobra pelo tempo em que o workgroup fica ativo, com pelo menos 60 segundos por uso. Em 4 RPU, a US$ 1,44 por hora, isso dá ao menos US$ 0,024 por minuto ativo. São 16 comandos. Se todos couberem em um só período de 5 minutos, o custo fica perto de US$ 0,12. Se cada um for cobrado à parte, com o mínimo de 60 segundos, fica perto de US$ 0,38. Comandos mais lentos custam mais. O Spectrum soma US$ 5 por TB lido, e a gold tem poucos MB.

**Para testar o SQL sem a AWS**, rode `scripts/testar-redshift-local.sh`, depois de `scripts/testar-dbt-local.sh`. Ele valida os dois arquivos com o `sqlglot`, no dialeto `redshift`, roda as consultas em DuckDB sobre a gold local e confere os totais. O `sqlglot` não conhece `create external schema`, então esse comando só tem o texto comparado com o esperado.

**Para desligar no mesmo dia**, aplique sem a variável. Isso apaga só o Redshift e mantém o resto do projeto:

```bash
terraform apply
```

Se `redshift_enabled` estiver em `terraform.tfvars`, deixe-a em `false`, porque o arquivo vale quando a variável não vem pela linha de comando.

## Como remover tudo

Em `infra/terraform`, apague tudo e depois confira. O script funciona de qualquer diretório:

```bash
terraform destroy
../../scripts/verificar-remocao.sh
```

O script usa só comandos de leitura da AWS CLI, em `us-east-1`, com as credenciais do seu shell. Para outro projeto, passe o nome, como em `verificar-remocao.sh meu-projeto`, ou defina `PROJETO`. O padrão é `corp-datalake`.

| Código | Significado | O que fazer |
|---|---|---|
| 0 | Imprime `REMOCAO_OK`: nada sobrou | Nada |
| 1 | Lista o que sobrou | Rode `terraform destroy` de novo. A API de tags pode trazer um recurso recém-apagado por um tempo: se ele já não existe, repita a verificação em alguns minutos |
| 2 | A AWS CLI falhou, por exemplo, por falta de credenciais ou de permissão | Corrija o acesso e rode de novo. Nada foi verificado |

Se o Redshift aparecer na lista, resolva primeiro, porque é o único recurso do projeto com custo por hora.

**Grupos de log do Glue:** os grupos `/aws-glue/jobs/*` não são do Terraform e sobram depois do `destroy`. O script só avisa sobre eles, e o código de saída continua 0. Eles podem servir a outros jobs da conta. Se não servirem, apague à mão. O `MSYS_NO_PATHCONV` impede o Git Bash de trocar o nome do grupo por um caminho do Windows, e não faz nada no Linux.

```bash
MSYS_NO_PATHCONV=1 aws logs delete-log-group --log-group-name /aws-glue/jobs/output --region us-east-1
MSYS_NO_PATHCONV=1 aws logs delete-log-group --log-group-name /aws-glue/jobs/error --region us-east-1
MSYS_NO_PATHCONV=1 aws logs delete-log-group --log-group-name /aws-glue/jobs/logs-v2 --region us-east-1
```

**Provedor OIDC:** o `terraform destroy` também apaga o provedor OIDC do GitHub, se ele estiver no state, mesmo que outro repositório da conta o use. Nesse caso, veja o `terraform state rm` em [Rodar pelo GitHub Actions](#rodar-pelo-github-actions) e rode-o antes do `destroy`.

**Segredos do Query Editor:** se você guardou credenciais no Query Editor, ele pode ter criado um segredo com o prefixo `redshiftqueryeditor`, que é cobrado. O script só encontra esse segredo se o nome dele tiver o nome do projeto ou se ele tiver a tag do projeto. Confira e apague à mão, se for o caso.

## Regras de custo

- Usar só `us-east-1`.
- Não usar crawler agendado, NAT Gateway nem chave KMS própria.
- Manter o limite por consulta no workgroup do Athena. Consultas canceladas pelo limite ainda são cobradas.
- Fixar o Redshift Serverless em 4 RPU, porque o padrão é 128.
- Apagar o Redshift no mesmo dia da demonstração.
- Lembrar que o alerta de orçamento só avisa: ele não bloqueia gastos.
