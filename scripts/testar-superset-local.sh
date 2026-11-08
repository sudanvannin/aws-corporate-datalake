#!/usr/bin/env bash
# Testa o Superset local de ponta a ponta, contra a gold local em DuckDB.
# Nenhum passo chama a AWS: gold_athena não é provisionado, e as credenciais são removidas do ambiente.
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

# O Git Bash converteria os caminhos do container em caminhos do Windows.
export MSYS_NO_PATHCONV=1

python_dbt="$(executavel_do_venv .venv-dbt python)"
[ -n "$python_dbt" ] || falhar "Python de .venv-dbt/ não encontrado. Veja a seção Gold com dbt do README."
docker info >/dev/null 2>&1 || falhar "o Docker não está disponível: inicie o daemon e rode de novo."
[ -f data/dbt-local.duckdb ] || falhar "data/dbt-local.duckdb não encontrado: rode scripts/testar-dbt-local.sh antes."

unset AWS_PROFILE AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
unset ATHENA_S3_STAGING_DIR ATHENA_WORK_GROUP

gerar_segredo() {
  "$python_dbt" -I -c "import secrets; print(secrets.token_urlsafe(48))"
}

SUPERSET_SECRET_KEY="$(gerar_segredo)"
SUPERSET_ADMIN_PASSWORD="$(gerar_segredo)"
export SUPERSET_SECRET_KEY SUPERSET_ADMIN_PASSWORD

# A consulta vem antes de o container abrir o arquivo.
echo "==> Receita na gold local"
SUPERSET_ESPERADO="$("$python_dbt" -I - <<'PY'
import sys
from pathlib import Path

import duckdb
import yaml

conexao = duckdb.connect("data/dbt-local.duckdb", read_only=True)
# Um dataset físico com coluna que a gold não tem só quebraria ao abrir o gráfico.
for arquivo in sorted(Path("local/superset/dashboards/datasets").rglob("*.yaml")):
    dataset = yaml.safe_load(arquivo.read_text(encoding="utf-8"))
    if dataset["sql"]:
        continue
    na_gold = [
        linha[0]
        for linha in conexao.execute(
            "select column_name from information_schema.columns "
            "where table_schema = 'gold' and table_name = ? order by ordinal_position",
            [dataset["table_name"]],
        ).fetchall()
    ]
    no_yaml = [coluna["column_name"] for coluna in dataset["columns"]]
    if no_yaml != na_gold:
        sys.exit(f"{arquivo}: colunas {no_yaml}, e a gold tem {na_gold}")
print(conexao.execute("select sum(valor_total_brl) from gold.fct_vendas").fetchone()[0])
PY
)" || falhar "a gold em data/dbt-local.duckdb não confere com os datasets: rode scripts/testar-dbt-local.sh antes."
export SUPERSET_ESPERADO
echo "sum(valor_total_brl)=$SUPERSET_ESPERADO"

# O unset acima não basta: o compose também lê as variáveis repassadas de um .env na pasta do projeto
# e de COMPOSE_ENV_FILES. Um --env-file vazio substitui o .env. O arquivo fica em data/, ignorada pelo
# Git, com caminho relativo, porque o docker do Windows não acharia um caminho /tmp do Git Bash.
unset COMPOSE_ENV_FILES
env_vazio="$(mktemp data/superset-env-vazio.XXXXXX)"

# Projeto próprio, para o teste não tocar no volume de quem usa o Superset local.
compose=(docker compose --env-file "$env_vazio" -p superset-local-teste -f local/superset/docker-compose.yml)

limpar() {
  local codigo=$?
  trap - EXIT
  "${compose[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || {
    echo "ERRO: não foi possível remover o container e o volume do teste." >&2
    [ "$codigo" -ne 0 ] || codigo=1
  }
  rm -f "$env_vazio"
  exit "$codigo"
}
trap limpar EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

echo "==> Isolamento da AWS"
# A saída resolvida tem os segredos: ela só passa pelo pipe, e o Python imprime apenas nomes.
"${compose[@]}" config --format json | "$python_dbt" -I -c '
import json
import sys

ambiente = json.load(sys.stdin.buffer)["services"]["superset"]["environment"]
nomes = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "ATHENA_S3_STAGING_DIR",
    "ATHENA_WORK_GROUP",
)
repassadas = [nome for nome in nomes if ambiente.get(nome)]
if repassadas:
    raise SystemExit("variaveis repassadas ao container: " + ", ".join(repassadas))
print("ISOLAMENTO_OK variaveis=" + str(len(nomes)))
' || falhar "o compose repassaria variáveis da AWS ou do Athena ao container: nada foi iniciado."

mostrar_logs_e_falhar() {
  # Os segredos não aparecem nos logs: a conferência no fim do teste garante isso.
  "${compose[@]}" logs --no-color --tail 60 >&2 || true
  falhar "$1"
}

echo "==> Imagem"
"${compose[@]}" build

echo "==> Serviço"
"${compose[@]}" up -d

echo "==> Esperando /health"
limite=300
inicio=$SECONDS
# Redirecionamento, e não -o /dev/null: com MSYS_NO_PATHCONV, o curl do Windows não acharia esse caminho.
until curl -fsS --noproxy '*' --max-time 5 http://127.0.0.1:8088/health >/dev/null 2>&1; do
  [ -n "$("${compose[@]}" ps --status running -q superset)" ] \
    || mostrar_logs_e_falhar "o container parou durante a inicialização."
  [ $((SECONDS - inicio)) -lt "$limite" ] \
    || mostrar_logs_e_falhar "/health não respondeu em $limite segundos."
  sleep 3
done
echo "/health respondeu em $((SECONDS - inicio)) segundos"

echo "==> API"
"$python_dbt" -I -X utf8 - <<'PY' || mostrar_logs_e_falhar "a verificação pela API falhou."
import http.cookiejar
import json
import os
import urllib.error
import urllib.request
from decimal import Decimal

BASE = "http://127.0.0.1:8088"
TOLERANCIA = Decimal("0.01")
METRICA = "receita_brl"
GRAFICOS = {
    "Receita em BRL por mês": "ano_mes",
    "Receita em BRL por categoria de produto": "categoria",
    "Receita em BRL por território": "territorio",
    "Receita total em BRL": None,
}
DATASETS = {"fct_vendas", "dim_data", "dim_produto", "dim_territorio"}
esperado = Decimal(os.environ["SUPERSET_ESPERADO"])
sem_proxy = urllib.request.ProxyHandler({})
sessao = urllib.request.build_opener(
    sem_proxy, urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
)
anonimo = urllib.request.build_opener(sem_proxy)
cabecalhos = {"Content-Type": "application/json"}


def chamar(caminho, corpo=None, cliente=sessao, extras=None):
    dados = None if corpo is None else json.dumps(corpo).encode()
    requisicao = urllib.request.Request(
        BASE + caminho, data=dados, headers={**cabecalhos, **(extras or {})}
    )
    with cliente.open(requisicao, timeout=120) as resposta:
        return json.load(resposta)


# Sem autenticação, antes de obter qualquer token ou cookie.
for caminho in ("/api/v1/dashboard/", "/api/v1/chart/", "/api/v1/database/"):
    try:
        anonimo.open(BASE + caminho, timeout=30)
    except urllib.error.HTTPError as erro:
        if erro.code != 401:
            raise SystemExit(f"{caminho} sem autenticacao: esperado 401, veio {erro.code}")
    else:
        raise SystemExit(f"{caminho} respondeu sem autenticacao")
print("SEM_AUTENTICACAO_RECUSADO status=401")

token = chamar(
    "/api/v1/security/login",
    {
        "username": "admin",
        "password": os.environ["SUPERSET_ADMIN_PASSWORD"],
        "provider": "db",
        "refresh": False,
    },
)["access_token"]
cabecalhos["Authorization"] = f"Bearer {token}"
cabecalhos["X-CSRFToken"] = chamar("/api/v1/security/csrf_token/")["result"]
cabecalhos["Referer"] = BASE

bancos = {b["database_name"] for b in chamar("/api/v1/database/")["result"]}
if bancos != {"gold_local"}:
    raise SystemExit(f"bancos inesperados: {sorted(bancos)}")

datasets = {d["table_name"] for d in chamar("/api/v1/dataset/?q=(page_size:100)")["result"]}
faltando = DATASETS - datasets
if faltando:
    raise SystemExit(f"datasets ausentes: {sorted(faltando)}")

painel = chamar("/api/v1/dashboard/vendas")["result"]
if painel["dashboard_title"] != "Vendas":
    raise SystemExit(f"dashboard inesperado: {painel['dashboard_title']}")

graficos = {g["slice_name"]: g for g in chamar("/api/v1/dashboard/vendas/charts")["result"]}
if set(graficos) != set(GRAFICOS):
    raise SystemExit(f"graficos inesperados: {sorted(graficos)}")

print(f"esperado={esperado}")
for nome, eixo in GRAFICOS.items():
    # Os mesmos campos que o navegador usa para montar a consulta do gráfico.
    formulario = graficos[nome]["form_data"]
    id_dataset = int(str(formulario["datasource"]).split("__")[0])
    consulta = {
        "columns": [formulario["x_axis"]] if eixo else [],
        "metrics": formulario.get("metrics") or [formulario["metric"]],
        "filters": [],
        "extras": {},
        "row_limit": formulario.get("row_limit", 1000),
    }
    if eixo and formulario["x_axis"] != eixo:
        raise SystemExit(f"{nome}: eixo inesperado {formulario['x_axis']}")
    resultado = chamar(
        "/api/v1/chart/data",
        {
            "datasource": {"id": id_dataset, "type": "table"},
            "force": True,
            "queries": [consulta],
            "result_format": "json",
            "result_type": "full",
        },
    )["result"][0]
    linhas = resultado["data"]
    if not linhas or len(linhas) >= consulta["row_limit"]:
        raise SystemExit(f"{nome}: {len(linhas)} linhas, com limite {consulta['row_limit']}")
    if eixo and any(linha[eixo] in (None, "") for linha in linhas):
        raise SystemExit(f"{nome}: linha sem {eixo}")
    soma = sum(Decimal(str(linha[METRICA])) for linha in linhas)
    diferenca = abs(soma - esperado)
    print(f"{nome}: linhas={len(linhas)} soma={soma:.2f} diferenca={diferenca:.4f}")
    if diferenca > TOLERANCIA:
        raise SystemExit(f"{nome}: nao reconcilia com fct_vendas")
print("RECONCILIACAO_OK")
PY

echo "==> Definições para o Athena, sem importar e sem conectar"
"${compose[@]}" exec -T superset bash /app/provisionar.sh derivar-athena \
  /tmp/definicoes-athena/dashboards s3://bucket-falso/resultados/ workgroup-falso
"${compose[@]}" exec -T superset python - <<'PY' || mostrar_logs_e_falhar "as definições para o Athena são inválidas."
import os
from pathlib import Path

import sqlalchemy
import yaml
from superset.app import create_app

raiz = Path("/tmp/definicoes-athena/dashboards")
contents = {
    caminho.relative_to(raiz).as_posix(): caminho.read_text(encoding="utf-8")
    for caminho in raiz.rglob("*.yaml")
}
for nome, texto in contents.items():
    if "gold_local" in nome or "gold_local" in texto or "-a000-" in texto or "duckdb" in texto:
        raise SystemExit(f"{nome}: ainda aponta para a gold local")

banco = yaml.safe_load(contents["databases/gold_athena.yaml"])
url = sqlalchemy.engine.make_url(banco["sqlalchemy_uri"])
if url.username or url.password or banco["allow_dml"]:
    raise SystemExit("gold_athena: credenciais na URL ou DML habilitado")
argumentos = sqlalchemy.create_engine(url).dialect.create_connect_args(url)[1]
for chave, valor in {
    "region_name": "us-east-1",
    "schema_name": "corp_datalake_gold",
    "s3_staging_dir": "s3://bucket-falso/resultados/",
    "work_group": "workgroup-falso",
}.items():
    if argumentos[chave] != valor:
        raise SystemExit(f"gold_athena: {chave}={argumentos[chave]}")

with create_app().app_context():
    from superset.commands.dashboard.importers.v1 import ImportDashboardsCommand

    # Só valida o esquema dos arquivos e consulta os metadados locais.
    ImportDashboardsCommand(contents, overwrite=True).validate()
print(f"ATHENA_DEFINICOES_OK arquivos={len(contents)}")
PY

echo "==> Recursos"
imagem="$("${compose[@]}" images -q superset | head -n 1)"
echo "imagem_bytes=$(docker image inspect "$imagem" --format '{{.Size}}')"
# O arquivo só existe com cgroup v2.
pico="$("${compose[@]}" exec -T superset sh -c 'cat /sys/fs/cgroup/memory.peak 2>/dev/null || echo indisponivel')"
echo "pico_memoria_bytes=$pico"

logs="$("${compose[@]}" logs --no-color)"
for segredo in "$SUPERSET_SECRET_KEY" "$SUPERSET_ADMIN_PASSWORD"; do
  if grep -qF -- "$segredo" <<<"$logs"; then
    falhar "um segredo apareceu nos logs do container."
  fi
done

echo "SUPERSET_LOCAL_OK"
