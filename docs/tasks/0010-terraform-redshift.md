# 0010. Redshift da demonstração e verificação da remoção

- Papel: platform-engineer
- Fase do README: 5

## Objetivo
Ter o Redshift Serverless da demonstração desligado por padrão e com gasto limitado, e um script que comprova que nada sobrou depois da remoção. Também corrigir as permissões de metadados da role `analyst`. Nenhuma chamada à AWS nesta tarefa. Veja o ADR 0002.

## Escopo
- `infra/terraform/redshift.tf`, `iam.tf`, `variables.tf` e `outputs.tf`
- `scripts/verificar-remocao.sh`
- `tests/test_terraform_redshift.py` e `tests/test_verificar_remocao.py`
- `README.md`: seção "Demonstração com Redshift", seção "Como remover tudo" e tabela de status
- Esta tarefa e o ADR 0002 são do arquiteto: não os altere

## Fora do escopo
- `terraform apply`, `destroy` e `plan`.
- O SQL da demonstração e seu executor: é a tarefa seguinte.
- `src/`, `dbt/` e `local/`.

## Contratos

### Redshift
Todos os recursos e `data sources` deste arquivo têm `count = var.redshift_enabled ? 1 : 0`. Variável `redshift_enabled`, `bool`, padrão `false`.

- `data "aws_vpc" "padrao"` com `default = true` e `data "aws_subnets"` dessa VPC. `data "aws_security_group"`: o `default` dessa VPC. Nenhum recurso de rede é criado.
- `aws_redshiftserverless_namespace` `${var.project}`: `db_name = "demo"`, `admin_username = "admin_demo"`, `manage_admin_password = true`, sem `admin_user_password`, e a role abaixo em `iam_roles` e `default_iam_role_arn`.
- `aws_redshiftserverless_workgroup` `${var.project}`: `base_capacity = 4`, `publicly_accessible = false`, `enhanced_vpc_routing = false`, subnets e grupo de segurança acima, e `max_capacity = var.redshift_max_capacity`. A variável é `number`, com padrão 4 e validação de no mínimo 4. A documentação não confirma o valor mínimo aceito: se a AWS recusar 4, o `apply` falha sem criar o workgroup, e o README explica como escolher um valor maior.
- `aws_redshiftserverless_usage_limit`: `usage_type = "serverless-compute"`, `period = "daily"`, `amount = 2`, `breach_action = "deactivate"`, no workgroup.

### Role do Redshift
`${var.project}-redshift`, com `count` igual ao dos recursos acima. Confiança: `redshift.amazonaws.com` e `redshift-serverless.amazonaws.com`, se a documentação confirmar os dois. Permissões: `glue_read_actions` no catálogo e no banco gold e suas tabelas; `s3:ListBucket` e `s3:GetBucketLocation` na gold; `s3:GetObject` em `gold/*`. Nada na silver nem na raw.

### Role `analyst`
Acrescentar `athena:ListDatabases`, `athena:ListTableMetadata`, `athena:GetTableMetadata` e `athena:GetDataCatalog` em `arn:aws:athena:<região>:<conta>:datacatalog/AwsDataCatalog`. O Superset usa essas ações no inspetor de schemas. Nenhuma outra permissão muda.

### Saídas
Com `redshift_enabled = false`, as saídas são `null`, sem erro: `redshift_workgroup`, `redshift_database` e `redshift_admin_secret_arn`, esta marcada `sensitive` se o provider exigir.

### `scripts/verificar-remocao.sh`
Script para o usuário rodar depois do `terraform destroy`. Usa só comandos de leitura da AWS CLI, sempre em `us-east-1`. `set -euo pipefail`, e executável de qualquer diretório. Recebe `PROJETO`, com padrão `corp-datalake`.

Confere:
- `aws resourcegroupstaggingapi get-resources` com a tag `Project=<projeto>`, ignorando recursos marcados como já apagados, se a API os trouxer.
- `aws s3api list-buckets`: nenhum bucket com o prefixo do projeto.
- `aws redshift-serverless list-workgroups` e `list-namespaces`: nenhum com o nome do projeto. Esse é o único recurso com custo por hora, e a mensagem precisa dizer isso.
- `aws secretsmanager list-secrets`: nenhum segredo cujo nome tenha `redshift` e o nome do namespace, ou com a tag do projeto.
- `aws logs describe-log-groups`: grupos `/aws/lambda/<projeto>-*`. Os grupos `/aws-glue/jobs/*` são só um aviso, sem falha, porque não são do Terraform.
- `aws iam list-roles`: nenhuma role com o prefixo `<projeto>-`.
- `aws stepfunctions list-state-machines`, `aws glue get-databases` e `aws athena list-work-groups`.

Termina com código 0 e imprime `REMOCAO_OK` se não sobrou nada, ou lista o que sobrou e termina com código 1. Falha de autenticação ou de permissão na AWS CLI é código 2, nunca `REMOCAO_OK`.

### Testes
- `tests/test_terraform_redshift.py`: os critérios de verificação do ADR 0002, a role sem silver nem raw, as permissões novas do `analyst` só no catálogo de dados.
- `tests/test_verificar_remocao.py`: roda o script em `bash` com um `aws` falso no `PATH`, sem rede: tudo vazio dá código 0; cada recurso que sobra dá código 1 e aparece na saída; `aws` falhando dá código 2 e nunca imprime `REMOCAO_OK`; o `aws` falso registra as chamadas, e todas são de leitura (`list-*`, `describe-*`, `get-*`). Nenhum `tmp_path` do pytest: use `tempfile`.

### README
- "Demonstração com Redshift": custo por hora, trava de 2 RPU-hora, como ligar com `terraform apply -var redshift_enabled=true`, como desligar no mesmo dia, e que o alerta de orçamento não bloqueia gastos.
- "Como remover tudo": `terraform destroy`, `scripts/verificar-remocao.sh`, o que fazer com os grupos de log do Glue, e que `terraform destroy` também apaga o provedor OIDC.
- Tabela de status: a fase 5 passa a "Terraform e scripts escritos, ainda não aplicados", depois da tarefa seguinte.

## Critérios de aceitação
1. `terraform fmt -check -recursive infra/terraform` termina com código 0.
2. `terraform -chdir=infra/terraform init -backend=false` termina com código 0, e `terraform -chdir=infra/terraform validate` passa.
3. `.venv/Scripts/python -m pytest` passa.
4. `git grep -nE 'resource "aws_(vpc|subnet|nat_gateway|kms_key|glue_crawler)"' infra/terraform` não encontra nada, e `git grep -nE "admin_user_password|AKIA" infra/terraform` também não.
5. `bash -n scripts/verificar-remocao.sh` passa, e `git ls-files --eol -s scripts/verificar-remocao.sh` mostra LF e `100755`.
6. `git diff --name-only main...HEAD` lista só arquivos do escopo, mais a tarefa e o ADR, nos commits do arquiteto. `git status --short` termina vazio.
7. O relatório declara que nenhum comando alterou recursos na AWS, diz o que confirmou sobre `max_capacity` e o principal de confiança, e lista o que só o primeiro `apply -var redshift_enabled=true` verifica.
