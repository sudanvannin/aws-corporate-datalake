#!/usr/bin/env bash
# Testa o job Spark de vendas no container do Glue, com caminhos locais.
# Nenhum passo chama a AWS: o compose usa credenciais falsas, e não há S3 no teste.
set -euo pipefail

raiz="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$raiz"

falhar() {
  echo "ERRO: $1" >&2
  exit 1
}

# O Git Bash converteria os caminhos do container em caminhos do Windows.
export MSYS_NO_PATHCONV=1

docker info >/dev/null 2>&1 || falhar "o Docker não está disponível: inicie o daemon e rode de novo."

commit="$(sed -n 's/^COMMIT_ADVENTUREWORKS = "\([0-9a-f]\{40\}\)"$/\1/p' src/datalake/fontes.py)"
[ -n "$commit" ] || falhar "commit fixado não encontrado em src/datalake/fontes.py."
base="https://raw.githubusercontent.com/microsoft/sql-server-samples/$commit/samples/databases/adventure-works/oltp-install-script"

mkdir -p data/vendas
for tabela in SalesOrderHeader SalesOrderDetail; do
  arquivo="data/vendas/$tabela.csv"
  if [ ! -s "$arquivo" ]; then
    echo "==> Baixando $tabela.csv do commit $commit"
    # O nome final só aparece com o download completo.
    curl -fsSL --retry 3 -o "$arquivo.parcial" "$base/$tabela.csv" || falhar "falha ao baixar $tabela.csv."
    mv "$arquivo.parcial" "$arquivo"
  fi
done

echo "==> Glue"
# PYTHONPATH mantém o valor da imagem, que traz o awsglue. A pasta de trabalho fica em /tmp porque
# o Spark grava metastore e warehouse nela, e o teste só escreve em diretório temporário.
# -T porque o stdin do Git Bash e de execuções sem terminal não é um TTY.
workspace=/home/hadoop/workspace
docker compose -f local/docker-compose.yml run -T --rm \
  --workdir /tmp \
  -e "PYTHONPATH=$workspace/src:/usr/share/aws/glue-pds/PyGlue.zip:/usr/lib/spark/python/lib/" \
  -e PYTHONDONTWRITEBYTECODE=1 \
  glue spark-submit --master 'local[2]' --conf spark.log.level=WARN \
  "$workspace/local/glue/testar_vendas.py"
