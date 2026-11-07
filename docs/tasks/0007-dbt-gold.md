# 0007. Gold com dbt

- Papel: data-engineer
- Fase do README: 4

## Objetivo
Ter o projeto dbt com o modelo estrela por domínio, testado de ponta a ponta com os dados reais em DuckDB local, e compilado para o Athena, com o SQL validado no dialeto Trino, sem nenhuma chamada à AWS.

## Escopo
- `dbt/`: `dbt_project.yml`, `profiles.yml`, `models/`, `macros/` e `tests/`
- `requirements-dbt.txt`, com instalação em `.venv-dbt/`, separada porque o `dbt-athena` restringe as versões de `boto3`
- `scripts/gerar_silver_local.py` e `scripts/testar-dbt-local.sh`
- `tests/test_gerar_silver_local.py`
- `.gitignore`: `.venv-dbt/`, `dbt/target/`, `dbt/logs/` e `dbt/dbt_packages/`
- `README.md`: seção "Gold com dbt"
- Esta tarefa é do arquiteto: não a altere

## Fora do escopo
- Terraform, roles, workgroup e GitHub Actions: é a tarefa seguinte.
- Superset e Redshift.
- Alterar `src/` ou contratos da silver. Se a silver impedir um modelo, relate.
- Pacotes dbt externos, como `dbt_utils`: nada de `dbt deps`.

## Contratos

### Versões
`requirements-dbt.txt`: `dbt-core`, `dbt-athena`, `dbt-duckdb`, `duckdb` e `sqlglot`, com versões fixadas por `==`. Comece por `dbt-athena==1.11.1` e `dbt-duckdb==1.11.1`, com o `dbt-core` compatível. Se não houver combinação que resolva, relate.

### Perfis
`dbt/profiles.yml` não contém segredo, e o dbt lê credenciais do ambiente padrão da AWS.
- Target `athena`: `database: awsdatacatalog`, `schema: corp_datalake_gold`, `region_name: us-east-1`, `threads: 2`, e `work_group`, `s3_staging_dir` e `s3_data_dir` vindos de `env_var`. Nenhum bucket fixo no código.
- Target `local`: DuckDB em `data/dbt-local.duckdb`, com `threads: 2`. Sem extensão que dependa de rede.

### Fontes
Um único `source` `silver`, com `schema` de `env_var('DBT_SILVER_SCHEMA', 'corp_datalake_silver')`, e os nomes das tabelas do Glue, como `vendas_customer`, `vendas_sales_order_detail` e `bcb_ptax_cotacao`. No DuckDB, cada fonte aponta para `data/silver/<tabela>/dados.parquet` por `meta.external_location`, que o target `athena` ignora.

### Modelos
Todos materializados como `table`, com `format: parquet` e `write_compression: snappy` no Athena. Nomes em português, snake_case, em `models/gold/<dominio>/`. Os nomes das tabelas são únicos e sem prefixo.

| Domínio | Modelo | Grão | Conteúdo |
|---|---|---|---|
| `compartilhado` | `dim_data` | um dia | `data`, `ano`, `trimestre`, `mes`, `dia`, `ano_mes`, `dia_semana_iso` (segunda=1) e `fim_de_semana`, de 2006-01-01 a 2026-12-31, porque as datas de RH começam em 2006 |
| `compartilhado` | `dim_produto` | `product_id` | produto, subcategoria e categoria, com nulos virando `Sem categoria` |
| `vendas` | `fct_vendas` | `sales_order_id`, `sales_order_detail_id` | `data_pedido`, `customer_id`, `territory_id`, `product_id`, `special_offer_id`, `sales_person_id`, `online_order_flag`, `order_qty`, `unit_price`, `unit_price_discount`, `line_total`, `cambio_usd_brl`, `line_total_brl` |
| `vendas` | `dim_cliente` | `customer_id` | `territory_id`, `store_id`, `person_id` e `tipo_cliente` (`loja` se `store_id` não for nulo, senão `pessoa`) |
| `vendas` | `dim_territorio`, `dim_vendedor`, `dim_oferta` | a chave natural | atributos úteis da silver |
| `compras` | `fct_compras` | `purchase_order_id`, `purchase_order_detail_id` | `data_pedido`, `vendor_id`, `ship_method_id`, `employee_id`, `product_id`, quantidades, `unit_price`, `line_total`, `cambio_usd_brl`, `line_total_brl` |
| `compras` | `dim_fornecedor`, `dim_metodo_envio` | a chave natural | atributos úteis da silver |
| `producao` | `fct_ordem_producao` | `work_order_id` | `data_inicio`, `data_fim`, `data_prevista`, `product_id`, `scrap_reason_id`, `order_qty`, `stocked_qty`, `scrapped_qty` e `dias_de_atraso` |
| `producao` | `dim_motivo_refugo` | a chave natural | atributos úteis da silver |
| `rh` | `dim_funcionario` | `employee_id` | cargo, data de contratação, situação e departamento atual, sem nenhuma coluna excluída da silver |
| `rh` | `dim_departamento`, `dim_turno` | a chave natural | atributos úteis da silver |
| `rh` | `fct_salario` | `employee_id`, `rate_change_date` | `rate`, `pay_frequency` |
| `rh` | `fct_lotacao` | `employee_id`, `department_id`, `shift_id`, `start_date` | `start_date`, `end_date` |
| `financas` | `fct_cambio_diario` | `moeda`, `data` | ver abaixo |
| `financas` | `fct_cambio_adventureworks` | `currency_rate_id` | taxas de `CurrencyRate` |
| `financas` | `dim_moeda`, `dim_aliquota` | a chave natural | de `Currency` e `SalesTaxRate` |

### Câmbio
- `fct_cambio_diario` tem `cotacao_compra`, `cotacao_venda`, `paridade_compra`, `paridade_venda`, `data_cotacao_origem` e `dia_util`.
- Base: o último boletim `Fechamento` de cada `moeda` e dia. Se houver mais de um no mesmo dia, fica o de maior `data_hora_cotacao`.
- Para cada dia de `dim_data` até o último dia com cotação, um dia sem boletim repete o último valor anterior, com `dia_util = false`. Dias antes da primeira cotação ficam de fora.
- `cambio_usd_brl` nos fatos é `cotacao_venda` de `USD` na data do pedido. `line_total_brl` é `line_total` multiplicado pelo câmbio, arredondado a 2 casas, como `decimal(18,2)`. Faça os `cast` necessários para não estourar precisão no Athena.
- O AdventureWorks é tratado como USD. Registre essa premissa na descrição do modelo.

### Portabilidade
O SQL dos modelos roda em DuckDB e Trino. O que for diferente fica em macros com `adapter.dispatch`, como a geração da sequência de datas e o dia da semana. Toda coluna que começa de um `timestamp` da silver e representa dia vira `date` com `cast`.

### Testes dbt
Em `schema.yml` e `dbt/tests/`, sem pacote externo, com um teste genérico próprio para unicidade de várias colunas:
- `unique` e `not_null` em toda chave.
- `relationships` de cada fato com cada dimensão, inclusive `dim_data`. Chaves anuláveis só na parte não nula.
- Reconciliação com a silver: número de linhas e `sum(line_total)` iguais em `fct_vendas` e `fct_compras`, e número de linhas igual em `fct_ordem_producao`.
- Contagens esperadas com os dados fixados: `fct_vendas` com 121.317 linhas, `fct_compras` e `fct_ordem_producao` com as contagens reais que você medir, e `fct_ordem_producao` com 72.591.
- `cambio_usd_brl` e `line_total_brl` não nulos em todos os fatos.
- Unicidade de `moeda`, `data` em `fct_cambio_diario`, sem buracos entre a primeira e a última data de cada moeda.
- `unit_tests` do dbt em `fct_cambio_diario`, porque os dados reais não distinguem esta regra: dois `Fechamento` da mesma moeda e do mesmo dia, com cotações diferentes, deixam o de maior `data_hora_cotacao`.
- Nenhuma coluna da gold com os nomes `national_id_number`, `login_id`, `birth_date`, `marital_status`, `credit_card_id` ou `credit_card_approval_code`.

### Silver local
`scripts/gerar_silver_local.py`, rodado com `.venv` (o `pyarrow` já está lá):
- Baixa as 23 tabelas para `data/raw/`, se ainda não estiverem lá, usando `datalake.fontes`, e o PTAX de `USD` e `EUR` com a janela fixa de 2022-01-01 a 2026-10-31, para a execução local ser repetível.
- Gera `data/silver/<tabela_glue>/dados.parquet` com `transformar_tabela`, `transformar_ptax` e `parquet_em_bytes`, inclusive as duas tabelas de vendas, cuja paridade com o Spark a tarefa 0005 comprovou.
- Falha se alguma tabela tiver rejeição.

`data/` já é ignorada pelo Git.

### Script
`scripts/testar-dbt-local.sh`, com `set -euo pipefail`, executável de qualquer diretório do repositório, em Git Bash e Linux:
1. Gera a silver local.
2. `dbt build --target local`.
3. `dbt compile --target athena --no-populate-cache --no-introspect` com credenciais falsas, `AWS_ENDPOINT_URL=http://127.0.0.1:9` e `AWS_CONFIG_FILE` e `AWS_SHARED_CREDENTIALS_FILE` inexistentes, para nada chegar à AWS.
4. Valida todo SQL compilado de `dbt/target/compiled` com `sqlglot`, no dialeto `athena` ou `trino`: um erro de parser falha o script.
5. Imprime `DBT_LOCAL_OK` e as contagens das tabelas de fatos.

Se o `compile` no target `athena` tentar abrir conexão mesmo assim, relate, e use `dbt parse --target athena` mais o que for possível.

### README
A seção "Gold com dbt" explica como criar `.venv-dbt`, rodar o script e, depois do `apply`, rodar `dbt build --target athena`, com as variáveis de ambiente necessárias. A tabela de status só muda quando a fase 4 terminar.

## Critérios de aceitação
1. `.venv-dbt/Scripts/python -m pip install -r requirements-dbt.txt` termina com código 0.
2. `scripts/testar-dbt-local.sh` termina com código 0 e imprime `DBT_LOCAL_OK`: mostre o resumo do `dbt build`, com o número de modelos e testes, e o número de arquivos SQL validados pelo `sqlglot`.
3. Um segundo `scripts/testar-dbt-local.sh` termina igual, sem baixar nada de novo.
4. Consulta no DuckDB mostra, para um pedido real de `fct_vendas`, o câmbio de `USD` igual ao `Fechamento` do BCB na data do pedido, e, para um sábado, o câmbio da sexta-feira anterior com `dia_util = false`.
5. `.venv/Scripts/python -m pytest` passa, com testes em `tests/test_gerar_silver_local.py`, sem rede, para a falha em caso de rejeição e a reutilização de `data/raw/`.
6. `git grep -nE "s3://[a-z]|AKIA|aws_secret" dbt/` não encontra nada.
7. `git diff --name-only main...HEAD` lista só arquivos do escopo, mais a tarefa, no commit do arquiteto. `git status --short` termina vazio.
8. O relatório lista o que só a primeira execução no Athena verifica.
