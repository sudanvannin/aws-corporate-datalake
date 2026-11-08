#!/usr/bin/env bash
# Leva a gold ao Redshift, roda as consultas e reconcilia, tudo pela Data API (ADR 0002).
# Uso: REDSHIFT_WORKGROUP=... REDSHIFT_SECRET_ARN=... scripts/rodar-demo-redshift.sh
# Código de saída: 0 demonstração reconciliada; 1 um comando falhou ou houve divergência;
# 2 configuração ausente ou inválida, sem nenhuma chamada à AWS.
# O valor da senha nunca é lido: só o ARN do segredo é passado à Data API.
set -euo pipefail

raiz="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Um erro inesperado nunca pode virar REDSHIFT_DEMO_OK.
set -o errtrace
trap 'echo "ERRO: falha inesperada na linha $LINENO. A demonstração NÃO terminou." >&2; exit 1' ERR

regiao="us-east-1"
banco="demo"
workgroup="${REDSHIFT_WORKGROUP:-}"
arn_segredo="${REDSHIFT_SECRET_ARN:-}"
limite_segundos="${REDSHIFT_LIMITE_SEGUNDOS:-600}"
intervalo_segundos="${REDSHIFT_INTERVALO_SEGUNDOS:-5}"

export AWS_PAGER=""
# No Git Bash, um argumento com barra viraria um caminho do Windows antes de chegar ao aws.exe.
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL="*"

# As aspas de "terraform output" sem -raw e o null da variável desligada não são nomes válidos.
if ! [[ "$workgroup" =~ ^[a-z0-9-]+$ && "$workgroup" != "null" && "$arn_segredo" == arn:* ]]; then
  cat >&2 <<'MENSAGEM'
ERRO: defina REDSHIFT_WORKGROUP e REDSHIFT_SECRET_ARN. Nada foi executado.
Com o Redshift ligado, a partir da raiz do repositório:
  export REDSHIFT_WORKGROUP="$(terraform -chdir=infra/terraform output -raw redshift_workgroup)"
  export REDSHIFT_SECRET_ARN="$(terraform -chdir=infra/terraform output -raw redshift_admin_secret_arn)"
MENSAGEM
  exit 2
fi
if ! [[ "$limite_segundos" =~ ^[0-9]+$ && "$intervalo_segundos" =~ ^[0-9]+$ ]]; then
  echo "ERRO: REDSHIFT_LIMITE_SEGUNDOS e REDSHIFT_INTERVALO_SEGUNDOS precisam ser números inteiros. Nada foi executado." >&2
  exit 2
fi

# Deixa em comandos e nomes o que vier do arquivo. Cada comando termina com `;` no fim da linha,
# e o comentário logo acima dele é o seu título. Os comentários não vão para o Redshift.
comandos=()
nomes=()
ler_comandos() {
  local arquivo="$raiz/scripts/redshift/$1" linha comando="" titulo=""
  comandos=()
  nomes=()
  if [ ! -f "$arquivo" ]; then
    echo "ERRO: $arquivo não encontrado. Nada foi executado." >&2
    exit 1
  fi
  while IFS= read -r linha || [ -n "$linha" ]; do
    linha="${linha%$'\r'}"
    if [[ "$linha" =~ ^[[:space:]]*-- ]]; then
      titulo="${linha#*--}"
      titulo="${titulo# }"
      continue
    fi
    if [ -z "$comando" ] && ! [[ "$linha" =~ [^[:space:]] ]]; then
      titulo=""
      continue
    fi
    if [ -z "$titulo" ]; then
      titulo="$linha"
    fi
    if [[ "$linha" == *";" ]]; then
      comando+="${linha%;}"
      comandos+=("$comando")
      nomes+=("$1, comando ${#comandos[@]}: ${titulo%;}")
      comando=""
      titulo=""
    else
      comando+="$linha"$'\n'
    fi
  done <"$arquivo"
  if [ -n "$comando" ] || [ "${#comandos[@]}" -eq 0 ]; then
    echo "ERRO: $arquivo precisa terminar cada comando com ponto e vírgula. Nada foi executado." >&2
    exit 1
  fi
}

ler_comandos carga.sql
comandos_carga=("${comandos[@]}")
nomes_carga=("${nomes[@]}")
ler_comandos consultas.sql
comandos_consultas=("${comandos[@]}")
nomes_consultas=("${nomes[@]}")

# Vale também para as falhas, quando é mais fácil esquecer o workgroup ligado.
lembrar_de_desligar() {
  echo
  echo "IMPORTANTE: desligue o Redshift ainda hoje, porque ele é o único recurso do projeto com custo por hora. O comando é:"
  echo "cd \"$raiz/infra/terraform\" && terraform apply -var redshift_enabled=false"
}
trap lembrar_de_desligar EXIT

parar() {
  echo "ERRO: $1 A demonstração NÃO terminou." >&2
  exit 1
}

# Deixa a saída em $resposta. O aws.exe termina as linhas em CRLF. Os tempos da CLI impedem que uma
# chamada travada segure o executor, que só confere o prazo entre uma chamada e outra.
resposta=""
chamar() {
  local codigo=0
  resposta="$(aws redshift-data "$@" --region "$regiao" --output text --no-cli-pager \
    --cli-connect-timeout 10 --cli-read-timeout 30)" || codigo=$?
  resposta="${resposta//$'\r'/}"
  return "$codigo"
}

# Executa um comando e espera o fim. Deixa o Id em $id_comando.
id_comando=""
executar() {
  local nome="$1" sql="$2" inicio decorrido estado erro espera
  echo "==> $nome"
  inicio=$SECONDS
  chamar execute-statement --workgroup-name "$workgroup" --database "$banco" \
    --secret-arn "$arn_segredo" --sql "$sql" --query Id ||
    parar "o envio falhou em '$nome'."
  id_comando="$resposta"
  if [ -z "$id_comando" ] || [ "$id_comando" = "None" ]; then
    parar "a Data API não devolveu um Id em '$nome'."
  fi

  while :; do
    chamar describe-statement --id "$id_comando" --query '[Status, Error]' ||
      parar "não foi possível saber o estado de '$nome', Id $id_comando."
    estado="${resposta%%$'	'*}"
    erro="${resposta#*$'	'}"
    # Antes de olhar o estado: um FINISHED que chega depois do prazo também para a demonstração.
    decorrido=$((SECONDS - inicio))
    if [ "$decorrido" -ge "$limite_segundos" ]; then
      parar "tempo excedido, de $limite_segundos segundos, em '$nome'. Último estado: $estado. O comando pode continuar rodando. Para cancelar: aws redshift-data cancel-statement --id $id_comando --region $regiao"
    fi
    case "$estado" in
      FINISHED)
        return 0
        ;;
      FAILED | ABORTED)
        parar "o comando terminou em $estado em '$nome', Id $id_comando: $erro."
        ;;
      SUBMITTED | PICKED | STARTED) ;;
      *)
        parar "estado inesperado '$estado' em '$nome', Id $id_comando."
        ;;
    esac
    espera=$((limite_segundos - decorrido))
    if [ "$intervalo_segundos" -lt "$espera" ]; then
      espera="$intervalo_segundos"
    fi
    sleep "$espera"
  done
}

# Deixa em $linhas uma linha por registro, com os campos separados por tabulação. No modo text, a
# CLI aplica --query a cada página: uma página vazia imprime None. Um campo nulo vira NULL.
linhas=""
buscar_resultado() {
  local nome="$1" linha
  chamar get-statement-result --id "$id_comando" \
    --query "Records[*][*].not_null(stringValue, longValue, doubleValue, booleanValue, 'NULL')" ||
    parar "não foi possível ler o resultado de '$nome', Id $id_comando."
  linhas=""
  while IFS= read -r linha; do
    if [ -n "$linha" ] && [ "$linha" != "None" ]; then
      linhas+="$linha"$'\n'
    fi
  done <<<"$resposta"
  linhas="${linhas%$'\n'}"
}

for indice in "${!comandos_carga[@]}"; do
  executar "${nomes_carga[$indice]}" "${comandos_carga[$indice]}"
done

for indice in "${!comandos_consultas[@]}"; do
  executar "${nomes_consultas[$indice]}" "${comandos_consultas[$indice]}"
  buscar_resultado "${nomes_consultas[$indice]}"
  echo "$linhas"
done
# A última consulta é a reconciliação de demo.fct_vendas.
reconciliacao_demo="$linhas"

executar "reconciliação contra gold_externo.fct_vendas" \
  "select count(*) as linhas, sum(valor_total_brl) as receita_brl from gold_externo.fct_vendas"
buscar_resultado "reconciliação contra gold_externo.fct_vendas"
reconciliacao_externo="$linhas"
echo "$reconciliacao_externo"

# Sem uma linha de contagem e soma, como numa gold vazia, não há o que reconciliar.
formato=$'^[0-9]+\t-?[0-9]+(\\.[0-9]+)?$'
for reconciliacao in "$reconciliacao_demo" "$reconciliacao_externo"; do
  if ! [[ "$reconciliacao" =~ $formato ]]; then
    parar "resultado de reconciliação inválido: '$reconciliacao'."
  fi
done
if [ "$reconciliacao_demo" != "$reconciliacao_externo" ]; then
  parar "divergência na reconciliação. demo.fct_vendas: '$reconciliacao_demo'. gold_externo.fct_vendas: '$reconciliacao_externo'."
fi

echo "REDSHIFT_DEMO_OK"
