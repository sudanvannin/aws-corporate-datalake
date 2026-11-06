#!/usr/bin/env bash
# Smoke test do ambiente local: pytest, Glue no Docker e Lambda com SAM.
# Nenhum passo chama a AWS real nem usa credenciais do host.
set -euo pipefail

raiz="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$raiz"

falhar() {
  echo "ERRO: $1" >&2
  exit 1
}

# Scripts/ no Windows, bin/ no Linux.
executavel_do_venv() {
  local venv="$1" nome="$2"
  if [ -x "$venv/Scripts/$nome.exe" ]; then
    echo "$venv/Scripts/$nome.exe"
  elif [ -x "$venv/bin/$nome" ]; then
    echo "$venv/bin/$nome"
  fi
}

python_dev="$(executavel_do_venv .venv python)"
[ -n "$python_dev" ] || falhar "Python de .venv/ não encontrado. Veja a seção Desenvolvimento local do README."

sam_cmd="$(command -v sam || true)"
[ -n "$sam_cmd" ] || sam_cmd="$(executavel_do_venv .venv-sam sam)"
[ -n "$sam_cmd" ] || falhar "sam não encontrado no PATH nem em .venv-sam/. Veja a seção Desenvolvimento local do README."

# O SAM repassa ao container as credenciais que encontrar. Estas são falsas, e
# os caminhos inexistentes impedem a leitura de ~/.aws.
unset AWS_PROFILE
export AWS_ACCESS_KEY_ID=testing
export AWS_SECRET_ACCESS_KEY=testing
export AWS_SESSION_TOKEN=testing
export AWS_DEFAULT_REGION=us-east-1
export AWS_CONFIG_FILE="$raiz/.aws-sam/aws-config-inexistente"
export AWS_SHARED_CREDENTIALS_FILE="$raiz/.aws-sam/aws-credentials-inexistente"
export SAM_CLI_TELEMETRY=0

echo "==> pytest"
"$python_dev" -m pytest

docker info >/dev/null 2>&1 || falhar "o Docker não está disponível: inicie o daemon e rode de novo."

echo "==> Glue"
# -T porque o stdin do Git Bash e de execuções sem terminal não é um TTY.
docker compose -f local/docker-compose.yml run -T --rm glue

echo "==> SAM"
"$sam_cmd" build --region us-east-1 -t local/sam/template.yaml
# sam local invoke termina com 0 mesmo se a função falhar, então a resposta é conferida.
resposta="$("$sam_cmd" local invoke --region us-east-1 -t .aws-sam/build/template.yaml)"
echo "$resposta"
grep -Eq '"status": *"ok"' <<<"$resposta" || falhar "resposta inesperada do sam local invoke."

echo "Ambiente local OK"
