#!/usr/bin/env bash
# Valida o SQL da demonstração no Redshift e o roda em DuckDB, sobre a gold local em somente leitura.
# Nenhum passo chega à AWS.
set -euo pipefail

raiz="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$raiz"

falhar() {
  echo "ERRO: $1" >&2
  exit 1
}

# Scripts/ no Windows, bin/ no Linux.
if [ -x .venv-dbt/Scripts/python.exe ]; then
  python_dbt=.venv-dbt/Scripts/python.exe
elif [ -x .venv-dbt/bin/python ]; then
  python_dbt=.venv-dbt/bin/python
else
  falhar "Python de .venv-dbt/ não encontrado. Veja a seção Gold com dbt do README."
fi

[ -f data/dbt-local.duckdb ] || falhar "data/dbt-local.duckdb não encontrado. Rode antes scripts/testar-dbt-local.sh."

"$python_dbt" -I -X utf8 scripts/testar_redshift_local.py
