#!/usr/bin/env bash
# Inicializa o Superset no container: metadados, usuário, conexões e dashboards. Depois, inicia o servidor.
# Com "derivar-athena <destino> <s3_staging_dir> <work_group>", só gera as definições para o Athena,
# sem importar e sem conectar.
set -euo pipefail

definicoes=/app/dashboards

importar() {
  local origem="$1" pasta
  pasta="$(mktemp -d)"
  # O import-dashboards só lê um ZIP, com as definições dentro de uma pasta raiz.
  python -I -m zipfile -c "$pasta/pacote.zip" "$origem"
  superset import-dashboards --path "$pasta/pacote.zip" --username admin
  rm -rf "$pasta"
}

# Copia as definições, trocando banco, schema e identidade: o bloco -a000- das UUIDs vira -b000-.
# Com isso, a cópia convive com o dashboard local em vez de sobrescrevê-lo.
derivar_athena() {
  python -I - "$definicoes" "$@" <<'PY'
import re
import sys
from pathlib import Path
from urllib.parse import urlencode

origem, destino, staging, work_group = sys.argv[1:5]
parametros = urlencode({"s3_staging_dir": staging, "work_group": work_group})
uri = f"awsathena+rest://@athena.us-east-1.amazonaws.com:443/corp_datalake_gold?{parametros}"

for caminho in Path(origem).rglob("*.yaml"):
    texto = caminho.read_text(encoding="utf-8")
    texto = texto.replace("-a000-", "-b000-")
    texto = texto.replace("gold_local", "gold_athena")
    texto = re.sub(r"^sqlalchemy_uri: .*$", f'sqlalchemy_uri: "{uri}"', texto, flags=re.M)
    texto = re.sub(r"^schema: gold$", "schema: corp_datalake_gold", texto, flags=re.M)
    texto = re.sub(r"\bgold\.", "corp_datalake_gold.", texto)
    texto = re.sub(r"^dashboard_title: Vendas$", "dashboard_title: Vendas (Athena)", texto, flags=re.M)
    texto = re.sub(r"^slug: vendas$", "slug: vendas-athena", texto, flags=re.M)
    relativo = caminho.relative_to(origem).as_posix().replace("gold_local", "gold_athena")
    alvo = Path(destino) / relativo
    alvo.parent.mkdir(parents=True, exist_ok=True)
    alvo.write_text(texto, encoding="utf-8")
PY
}

if [ "${1:-}" = "derivar-athena" ]; then
  shift
  derivar_athena "$@"
  exit 0
fi

superset db upgrade
superset fab create-admin \
  --username admin \
  --firstname Admin \
  --lastname Local \
  --email admin@localhost.invalid \
  --password "$SUPERSET_ADMIN_PASSWORD"
superset init

importar "$definicoes"

if [ -n "${ATHENA_S3_STAGING_DIR:-}" ] && [ -n "${ATHENA_WORK_GROUP:-}" ]; then
  echo "Provisionando gold_athena"
  raiz_athena="$(mktemp -d)"
  derivar_athena "$raiz_athena/dashboards" "$ATHENA_S3_STAGING_DIR" "$ATHENA_WORK_GROUP"
  importar "$raiz_athena/dashboards"
  rm -rf "$raiz_athena"
fi

# O servidor não precisa da senha, que só serve para criar o usuário.
unset SUPERSET_ADMIN_PASSWORD
exec /usr/bin/run-server.sh
