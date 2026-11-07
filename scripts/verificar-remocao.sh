#!/usr/bin/env bash
# Confere, só com leituras, se nada do projeto sobrou na conta depois do terraform destroy.
# Uso: scripts/verificar-remocao.sh [projeto]. O padrão é $PROJETO ou corp-datalake.
# Código de saída: 0 nada sobrou; 1 sobrou algo; 2 não foi possível verificar.
set -euo pipefail

# Um erro inesperado também impede a verificação: nunca pode virar REMOCAO_OK nem "sobrou".
set -o errtrace
trap 'echo "ERRO: falha inesperada na linha $LINENO. A remoção NÃO foi verificada." >&2; exit 2' ERR

regiao="us-east-1"
projeto="${1:-${PROJETO:-corp-datalake}}"

# O nome entra nas consultas JMESPath. O namespace do Redshift só aceita este formato.
if ! [[ "$projeto" =~ ^[a-z0-9][a-z0-9-]*$ ]]; then
  echo "ERRO: nome de projeto inválido: '$projeto'. A remoção NÃO foi verificada." >&2
  exit 2
fi
# Como em local.db_prefix do Terraform: os bancos do Glue trocam o hífen por sublinhado.
prefixo_glue="${projeto//-/_}_"

export AWS_PAGER=""
# No Git Bash, /aws/lambda/... viraria um caminho do Windows antes de chegar ao aws.exe.
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL="*"

sobras=()
resultado=""

# Deixa em $resultado um nome por linha. Fora de uma substituição de comando, para o exit valer.
# No modo text, a CLI aplica --query a cada página: uma página vazia imprime None. O aws.exe
# termina as linhas em CRLF.
consultar() {
  local codigo=0
  resultado="$(aws "$@" --region "$regiao" --output text)" || codigo=$?
  if [ "$codigo" -ne 0 ]; then
    echo "ERRO: 'aws $1 $2' falhou com o código $codigo. Confira as credenciais e as permissões de leitura. A remoção NÃO foi verificada." >&2
    exit 2
  fi
  resultado="${resultado//$'\r'/}"
  resultado="${resultado//$'\t'/$'\n'}"
  local nome limpo=""
  while IFS= read -r nome; do
    if [ -n "$nome" ] && [ "$nome" != "None" ]; then
      limpo+="$nome"$'\n'
    fi
  done <<<"$resultado"
  resultado="$limpo"
}

registrar() {
  local nome
  while IFS= read -r nome; do
    if [ -n "$nome" ]; then
      sobras+=("$1: $nome")
    fi
  done <<<"$resultado"
}

conferir() {
  local rotulo="$1"
  shift
  consultar "$@"
  registrar "$rotulo"
}

# Secrets Manager é o único serviço aqui que marca o que já foi apagado. A API de tags não tem
# esse campo: um recurso recém-apagado aparece como sobra até o índice dela se atualizar.
consultar secretsmanager list-secrets --include-planned-deletion \
  --query 'SecretList[?DeletedDate].ARN'
ja_apagados=$'\n'"$resultado"$'\n'

consultar resourcegroupstaggingapi get-resources --tag-filters "Key=Project,Values=$projeto" \
  --query 'ResourceTagMappingList[].ResourceARN'
while IFS= read -r arn; do
  if [ -n "$arn" ] && [[ "$ja_apagados" != *$'\n'"$arn"$'\n'* ]]; then
    sobras+=("Recurso com a tag Project=$projeto: $arn")
  fi
done <<<"$resultado"

conferir "Bucket S3" s3api list-buckets \
  --query "Buckets[?starts_with(Name, '$projeto-')].Name"

rotulo_redshift="CUSTO POR HORA, apague já. Este é o único recurso do projeto com custo por hora."
conferir "$rotulo_redshift Workgroup do Redshift Serverless" redshift-serverless list-workgroups \
  --query "workgroups[?workgroupName == '$projeto' || starts_with(workgroupName, '$projeto-')].workgroupName"
conferir "$rotulo_redshift Namespace do Redshift Serverless" redshift-serverless list-namespaces \
  --query "namespaces[?namespaceName == '$projeto' || starts_with(namespaceName, '$projeto-')].namespaceName"

conferir "Segredo" secretsmanager list-secrets \
  --query "SecretList[?(contains(Name, 'redshift') && contains(Name, '$projeto')) || Tags[?Key == 'Project' && Value == '$projeto']].Name"

conferir "Grupo de log da Lambda" logs describe-log-groups \
  --log-group-name-prefix "/aws/lambda/$projeto-" --query 'logGroups[].logGroupName'

conferir "Role do IAM" iam list-roles \
  --query "Roles[?starts_with(RoleName, '$projeto-')].RoleName"

conferir "Máquina da Step Functions" stepfunctions list-state-machines \
  --query "stateMachines[?starts_with(name, '$projeto-')].name"

conferir "Banco do Glue" glue get-databases \
  --query "DatabaseList[?starts_with(Name, '$prefixo_glue')].Name"

conferir "Workgroup do Athena" athena list-work-groups \
  --query "WorkGroups[?Name == '$projeto' || starts_with(Name, '$projeto-')].Name"

# Estes grupos não são do Terraform e podem servir a outros jobs da conta: só um aviso.
consultar logs describe-log-groups --log-group-name-prefix "/aws-glue/jobs/" \
  --query 'logGroups[].logGroupName'
while IFS= read -r grupo; do
  if [ -n "$grupo" ]; then
    echo "AVISO: o grupo de log $grupo não é do Terraform e continua na conta. Veja a seção Como remover tudo do README."
  fi
done <<<"$resultado"

if [ "${#sobras[@]}" -gt 0 ]; then
  echo "Recursos que sobraram do projeto $projeto: ${#sobras[@]}"
  for sobra in "${sobras[@]}"; do
    echo "  - $sobra"
  done
  echo "Rode terraform destroy de novo. Um recurso que só aparece pela tag pode já ter sido apagado: nesse caso, repita a verificação em alguns minutos."
  exit 1
fi

echo "REMOCAO_OK"
