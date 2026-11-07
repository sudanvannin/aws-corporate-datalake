# 0013. Nomes da silver e caminhos sem domínio

- Papel: data-engineer
- Fase do README: 3

## Objetivo
Aplicar o ADR 0003 à raw e à silver: tabelas do Glue como `<origem>_<tabela>` e caminhos sem domínio, sem mudar nenhum valor dos dados.

## Escopo
- `src/datalake/`: `fontes.py`, `contratos.py`, `transformacao.py` e `vendas_spark.py`, só no necessário
- `dbt/models/gold/fontes.yml` e qualquer `source()` que use o nome antigo, sem renomear colunas da gold: isso é da tarefa 0014
- `scripts/gerar_silver_local.py`, `local/glue/testar_vendas.py` e o teste do container
- `tests/`: os testes que dependem dos nomes ou caminhos
- `README.md`: exemplos com o nome antigo, como `financas_currency`
- Esta tarefa e o ADR 0003 são do arquiteto: não os altere

## Fora do escopo
- Colunas da gold, Superset e Redshift: é a tarefa 0014.
- `infra/terraform/` e a ASL. A ingestão continua gravando só em `adventureworks/*` e `bcb/*`, e o pipeline passa os nomes da origem, como `SalesOrderHeader`, que não mudam. Se algo exigir mudança nesses arquivos, relate.
- `docs/primeira-execucao.md`, que é do arquiteto.

## Contratos
- Tabela do Glue: `adventureworks_<tabela_em_snake_case>` e `bcb_ptax_cotacao`.
- raw: `adventureworks/<tabela_em_snake_case>/load_date=AAAA-MM-DD/<Tabela>.csv`. O PTAX não muda.
- silver: `adventureworks/<tabela_em_snake_case>/dados.parquet` e `bcb/ptax_cotacao/dados.parquet`. Isso vale para o Spark também.
- Quarentena e temporário do Spark: já não têm domínio e não mudam.
- O domínio continua em `datalake.fontes`, porque a gold e a documentação o usam, mas não entra em nenhum nome nem caminho de raw ou silver.
- Local: `data/silver/<tabela_glue>/dados.parquet`. `data/raw/` pode ser apagada e baixada de novo.

## Critérios de aceitação
1. `.venv/Scripts/python -m pytest` passa, com um teste novo que confere, para as 23 tabelas e o PTAX, a forma `<origem>_<tabela>` e a ausência de qualquer nome de domínio nos caminhos da raw e da silver.
2. `.venv/Scripts/python -m pytest -m rede` passa.
3. `scripts/testar-dbt-local.sh` termina com `DBT_LOCAL_OK` e as mesmas contagens: `fct_vendas=121317`, `fct_compras=8845` e `fct_ordem_producao=72591`.
4. `scripts/testar-spark-local.sh`, com o daemon ligado, termina com `SPARK_VENDAS_OK` e paridade.
5. `scripts/testar-redshift-local.sh` e `scripts/testar-superset-local.sh` continuam passando, porque leem a gold, que não muda.
6. `git grep -nE "vendas_sales|compras_purchase|producao_work|rh_employee|financas_currency|adventureworks/(vendas|compras|producao|rh|financas)/" -- src dbt scripts local tests README.md` não encontra nada.
7. `git diff --name-only main...HEAD` lista só arquivos do escopo, mais a tarefa e o ADR, nos commits do arquiteto. `git status --short` termina vazio.
