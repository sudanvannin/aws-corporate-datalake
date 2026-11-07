#!/usr/bin/env bash
# Testa a gold de ponta a ponta com os dados reais em DuckDB e compila o SQL para o Athena.
# Nenhum passo chega à AWS: as credenciais são falsas, e o endpoint não aceita conexão.
set -euo pipefail

raiz="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Os caminhos data/... de profiles.yml e das fontes são relativos ao diretório de execução.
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
[ -n "$python_dev" ] || falhar "Python de .venv/ não encontrado. Veja a seção Gold com dbt do README."
python_dbt="$(executavel_do_venv .venv-dbt python)"
dbt_cmd="$(executavel_do_venv .venv-dbt dbt)"
[ -n "$dbt_cmd" ] || falhar "dbt de .venv-dbt/ não encontrado. Veja a seção Gold com dbt do README."

unset AWS_PROFILE
export AWS_ACCESS_KEY_ID=testing
export AWS_SECRET_ACCESS_KEY=testing
export AWS_SESSION_TOKEN=testing
export AWS_DEFAULT_REGION=us-east-1
# A porta 9 não atende: uma chamada que escape falha aqui, sem sair da máquina.
export AWS_ENDPOINT_URL=http://127.0.0.1:9
export AWS_CONFIG_FILE="$raiz/data/aws-config-inexistente"
export AWS_SHARED_CREDENTIALS_FILE="$raiz/data/aws-credentials-inexistente"
export DBT_SEND_ANONYMOUS_USAGE_STATS=false

opcoes_dbt=(--project-dir dbt --profiles-dir dbt)

echo "==> Silver local"
"$python_dev" scripts/gerar_silver_local.py

echo "==> dbt build --target local"
"$dbt_cmd" build "${opcoes_dbt[@]}" --target local

echo "==> dbt compile --target athena"
# Sem resíduo do target local, para o sqlglot ver só o SQL do Athena.
rm -rf dbt/target/compiled
DBT_ATHENA_WORK_GROUP=workgroup-falso \
DBT_ATHENA_S3_STAGING_DIR=s3://bucket-falso/resultados/ \
DBT_ATHENA_S3_DATA_DIR=s3://bucket-falso/gold/ \
  "$dbt_cmd" compile "${opcoes_dbt[@]}" --target athena --no-populate-cache --no-introspect

echo "==> sqlglot"
"$python_dbt" -I - <<'PY'
from pathlib import Path

import sqlglot

arquivos = sorted(Path("dbt/target/compiled").rglob("*.sql"))
if not arquivos:
    raise SystemExit("nenhum SQL compilado encontrado")
for caminho in arquivos:
    texto = caminho.read_text(encoding="utf-8")
    if "data/silver" in texto or "generate_series" in texto or "isodow" in texto:
        raise SystemExit(f"{caminho}: SQL do target local no Athena")
    try:
        sqlglot.parse(texto, dialect="athena")
    except sqlglot.errors.SqlglotError as exc:
        raise SystemExit(f"{caminho}: {exc}") from exc
print(f"SQLGLOT_OK arquivos={len(arquivos)} dialeto=athena")
PY

"$python_dbt" -I - <<'PY'
import duckdb

conexao = duckdb.connect("data/dbt-local.duckdb", read_only=True)
fatos = [
    linha[0]
    for linha in conexao.execute(
        "select table_name from information_schema.tables "
        "where table_schema = 'gold' and table_name like 'fct_%' order by 1"
    ).fetchall()
]
if not fatos:
    raise SystemExit("nenhuma tabela de fatos na gold local")
for fato in fatos:
    print(f"{fato}={conexao.execute(f'select count(*) from gold.{fato}').fetchone()[0]}")
PY

echo "DBT_LOCAL_OK"
