# Roteiro da primeira execução na AWS

Tudo neste repositório foi testado sem chamar a AWS. Este roteiro leva à primeira execução real e lista o que só ela confirma. Todos os comandos são para você rodar: os agentes do projeto não aplicam nada.

Rode em ordem, sem pular as conferências. Cada etapa só depende das anteriores. Ao terminar a sessão, vá para a etapa 8.

## Custo esperado

| Etapa | Custo estimado | Observação |
|---|---|---|
| S3, Lambda, Step Functions, Glue Catalog e Athena | Centavos | Os dados têm poucos MB, e o Athena cobra US$ 5 por TB lido |
| Job Glue | Cerca de US$ 0,03 por execução do pipeline | 2 DPU, cobrança mínima de 1 minuto, duas tabelas |
| Redshift, se ligado | Perto de US$ 0,72 por dia, sem garantia | US$ 1,44 por hora em 4 RPU, com a trava de 2 RPU-hora |
| Secrets Manager, se o Redshift estiver ligado | Menos de US$ 0,02 por dia | Cobrança proporcional |

Os valores são estimativas, não medições. **O alerta de orçamento só avisa: ele não bloqueia gastos.**

## Antes de começar

- Use um usuário IAM com credenciais temporárias, nunca as do root. Confira com `aws sts get-caller-identity`.
- Confirme a região `us-east-1`.
- Crie `infra/terraform/terraform.tfvars` a partir do exemplo e preencha `alert_email`.
- Instale os venvs conforme o README.
- A pasta `%TEMP%\pytest-of-felip` está inacessível nesta máquina e faz o `tmp_path` do pytest falhar. Os testes do projeto não dependem dela, mas vale apagá-la.

## 1. Plano

```bash
cd infra/terraform
terraform init
terraform plan -out=fase3.tfplan
python -m zipfile -l .build/lambda.zip
```

Confira:
- [ ] O plano só cria recursos, sem substituições, e não contém Redshift.
- [ ] O zip tem `datalake/ingestao.py` e `datalake/transformacao.py` na raiz, sem `__pycache__` e sem `glue_jobs/`.

## 2. Aplicação

```bash
terraform apply fase3.tfplan
terraform output
```

Confira:
- [ ] A Step Functions aceitou a definição. É a primeira validação real da ASL.
- [ ] As funções usam a layer `AWSSDKPandas-Python312:32`. Se a conta não tiver acesso, ajuste `pandas_layer_arn` para a versão atual da documentação do AWS SDK for pandas.
- [ ] O agendamento está `DISABLED`.

## 3. Pipeline

```bash
aws stepfunctions start-execution --state-machine-arn "$(terraform output -raw state_machine_arn)"
```

Acompanhe até o fim com `aws stepfunctions describe-execution --execution-arn <arn>`.

Confira:
- [ ] A execução termina com `SUCCEEDED`, inclusive `TransformarVendas`.
- [ ] A raw tem 23 tabelas e 2 moedas.
- [ ] `aws s3 ls s3://<silver>/_quarentena/ --recursive` não lista nada.
- [ ] Os nomes `ErroTransitorio` e `ErroPermanente` chegam à Step Functions. Só aparece se houver erro: confira no histórico da execução, se houver.
- [ ] O job roda com 2 workers e termina dentro de 10 minutos.

No Athena, com o workgroup de `terraform output -raw athena_workgroup` e o banco `corp_datalake_silver`:

| Consulta | Esperado |
|---|---|
| `select count(*) from adventureworks_sales_order_header` | 31.465 |
| `select count(*) from adventureworks_sales_order_detail` | 121.317 |
| `select count(*) from adventureworks_work_order` | 72.591 |
| `select order_date from adventureworks_sales_order_header where sales_order_id = 43659` | `2022-05-30 00:00:00.000` |

A silver usa os nomes da origem, e a gold usa português (ADR 0003).

**A última consulta é importante.** O Parquet do Spark grava `isAdjustedToUTC=true`, e o da Lambda não. Um horário diferente indica deslocamento de fuso, que muda o dia dos pedidos na gold. Pare e investigue antes de seguir.

## 4. Gold

Assuma a role de `terraform output -raw dbt_role_arn` e defina as variáveis da seção "Gold com dbt" do README. Depois, da raiz do repositório:

```bash
.venv-dbt/Scripts/dbt build --project-dir dbt --profiles-dir dbt --target athena
```

Localmente são 151 nós: 21 modelos, 129 testes e 1 teste unitário.

Confira:
- [ ] O `dbt build` termina com `ERROR=0`. É a primeira execução real do SQL no Trino.
- [ ] `aws s3 ls s3://<gold>/ --recursive` mostra as tabelas, e **o bucket de resultados não tem uma pasta `tables/`**. Tabelas nesse bucket expiram em 7 dias.
- [ ] `aws athena get-work-group --work-group <dbt>` mostra `BytesScannedCutoffPerQuery`.
- [ ] Um segundo `dbt build` também termina sem erro: ele apaga e recria as tabelas.

Pontos com mais chance de falhar, porque os testes locais não os alcançam:
- `unnest(sequence(...))`, `day_of_week`, `date_diff` e a multiplicação decimal de `valor_total_brl`.
- O teste `gold_segue_o_padrao_de_nomes`, que lê o `information_schema` do Athena.
- `AccessDenied` em `glue:GetDatabases`, em `list_schemas`: acrescente o ARN `database/*` a essa ação na role `dbt`.
- O `unit_tests` de `fct_cambio_diario`, que no Athena ainda não rodou.

No banco `corp_datalake_gold`:

| Consulta | Esperado |
|---|---|
| `select count(*) from fct_vendas` | 121.317 |
| `select count(*) from fct_compras` | 8.845 |
| `select count(*) from fct_ordem_producao` | 72.591 |
| `select sum(valor_total_brl) from fct_vendas` | 588.918.697,22 |
| `select cambio_usd_brl from fct_vendas where pedido_id = 43706 and item_pedido_id = 362` | 4,77650 |

## 5. Superset

Siga a seção "Superset local" do README, com as credenciais temporárias da role `analyst` e o workgroup principal.

Confira:
- [ ] O dashboard `Vendas (Athena)` mostra a mesma receita total da tabela acima.
- [ ] O navegador de schemas do SQL Lab funciona, com as permissões de metadados do `analyst`.
- [ ] Como `analyst`, `aws s3 cp s3://<silver>/_quarentena/qualquer-chave -` é negado.

## 6. GitHub Actions (opcional)

O repositório ainda não tem remoto. Se quiser usar o CI e a gold pelo GitHub:

1. Crie o repositório e faça o push.
2. Defina `github_repository` em `terraform.tfvars` e aplique.
3. Defina as variáveis do repositório da seção "Gold com dbt" do README.
4. Rode o workflow `dbt gold` na `main`.

Confira:
- [ ] O job `ci` passa em Linux. Nada foi testado em Linux até aqui.
- [ ] A API do Banco Central responde a partir do runner. Se não responder, o job do dbt precisa de cache ou de mais tempo.
- [ ] A troca do token OIDC funciona. Personalizar o `sub` no repositório ou na organização quebra a confiança.

## 7. Demonstração com Redshift (no mesmo dia)

Ela depende da gold da etapa 4.

```bash
terraform apply -var redshift_enabled=true
export REDSHIFT_WORKGROUP="$(terraform output -raw redshift_workgroup)"
export REDSHIFT_SECRET_ARN="$(terraform output -raw redshift_admin_secret_arn)"
cd ../..
scripts/rodar-demo-redshift.sh
```

Confira:
- [ ] O `apply` aceitou `max_capacity = 4`. Se recusar, o workgroup não é criado, mas o namespace, a role e o segredo podem já existir: desligue ou escolha um teto maior de forma consciente, com `-var redshift_max_capacity=<n>`.
- [ ] A conta tem VPC padrão, com subnets em 3 zonas.
- [ ] O executor imprime `REDSHIFT_DEMO_OK`, e os totais batem com a etapa 4.
- [ ] O Spectrum lê a gold com a role `redshift`.

**Desligue assim que terminar**, em `infra/terraform`:

```bash
terraform apply -var redshift_enabled=false
aws redshift-serverless list-workgroups --region us-east-1
```

## 8. Remoção

```bash
cd infra/terraform
terraform destroy
cd ../..
scripts/verificar-remocao.sh
```

Confira:
- [ ] O script imprime `REMOCAO_OK`. A API de tags pode levar um tempo para se atualizar: um código 1 logo depois do `destroy` pode ser só isso, então repita depois de alguns minutos.
- [ ] Se você usou o Query Editor v2, apague segredos com o prefixo `redshiftqueryeditor`, que o script só encontra com o nome ou a tag do projeto.
- [ ] Os grupos `/aws-glue/jobs/*` sobram: apague-os se não forem de outro projeto.
- [ ] O custo aparece no Cost Explorer no dia seguinte. Compare com a tabela do início.

## Se algo falhar

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| Lambda de transformação: `No module named pyarrow` | Layer incompatível ou sem acesso | Conferir `pandas_layer_arn` |
| Lambda: timeout ou falta de memória | 256 MB e 120 s, ou 1024 MB e 300 s, não bastam | Aumentar em `lambda.tf`, e relatar o que foi medido |
| `AccessDenied` em `TransformarVendas` | Restrição de IAM ao ARN do job | Conferir a política da role `pipeline` e a referência de autorização do Glue |
| Job Glue: `ModuleNotFoundError: datalake` | `--extra-py-files` ou zip | Conferir `s3://<raw>/_artefatos/glue/` |
| Job Glue: falha em `_tmp/` ou `CopyObject` | Permissão da role `transform` | Conferir a política e os logs em `/aws-glue/jobs/error` |
| Horários deslocados no Athena | `isAdjustedToUTC` do Spark | Parar: a gold fica errada. Abrir uma tarefa antes de seguir |
| Tabelas da gold no bucket de resultados | dbt rodando no workgroup com imposição | Usar `terraform output -raw dbt_workgroup` |
| Consulta cancelada pelo limite | `athena_query_limit_mb` | Ver o tamanho real antes de aumentar. Consultas canceladas ainda são cobradas |
| `REMOCAO_OK` não aparece, com código 2 | Autenticação ou permissão da AWS CLI | Corrigir o acesso e rodar de novo. O resultado não é conclusivo |

Registre em uma nova tarefa o que precisar mudar, com o erro real: ela segue o fluxo normal do `AGENTS.md`.
