-- ADR 0003: toda coluna da gold segue o padrão de nomes. Cada linha devolvida é uma violação.
-- Sem as dependências, o teste poderia rodar antes dos modelos e ver um catálogo incompleto.
-- depends_on: {{ ref('dim_data') }}
-- depends_on: {{ ref('dim_produto') }}
-- depends_on: {{ ref('fct_vendas') }}
-- depends_on: {{ ref('dim_cliente') }}
-- depends_on: {{ ref('dim_territorio') }}
-- depends_on: {{ ref('dim_vendedor') }}
-- depends_on: {{ ref('dim_oferta') }}
-- depends_on: {{ ref('fct_compras') }}
-- depends_on: {{ ref('dim_fornecedor') }}
-- depends_on: {{ ref('dim_metodo_envio') }}
-- depends_on: {{ ref('fct_ordem_producao') }}
-- depends_on: {{ ref('dim_motivo_refugo') }}
-- depends_on: {{ ref('dim_funcionario') }}
-- depends_on: {{ ref('dim_departamento') }}
-- depends_on: {{ ref('dim_turno') }}
-- depends_on: {{ ref('fct_salario') }}
-- depends_on: {{ ref('fct_lotacao') }}
-- depends_on: {{ ref('fct_cambio_diario') }}
-- depends_on: {{ ref('fct_cambio_adventureworks') }}
-- depends_on: {{ ref('dim_moeda') }}
-- depends_on: {{ ref('dim_aliquota') }}
{# Termos em inglês que já existiram na gold, comparados por palavra entre os _. -#}
{% set proibidos = [
  'order', 'qty', 'line_total', 'unit_price', 'flag', 'rate', 'currency', 'customer',
  'product', 'territory', 'vendor', 'employee', 'start_date', 'end_date', 'pct',
] -%}
{# O DuckDB e o Athena dão nomes diferentes aos mesmos tipos, então a comparação usa lower(). -#}
{% set inteiros = ['integer', 'int', 'bigint', 'smallint', 'tinyint'] -%}
with colunas as (
  select
    table_name as tabela,
    column_name as coluna,
    '_' || lower(column_name) || '_' as palavras,
    lower(data_type) as tipo
  from information_schema.columns
  where table_schema = '{{ target.schema }}'
),

violacoes as (
  select tabela, coluna, 'fora de ^[a-z][a-z0-9_]*$' as regra
  from colunas
  where not {{ casa_padrao('coluna', '^[a-z][a-z0-9_]*$') }}

  union all

  select tabela, coluna, 'boolean sem eh_' as regra
  from colunas
  where tipo = 'boolean' and not {{ casa_padrao('coluna', '^eh_.*$') }}

  union all

  select tabela, coluna, 'date sem data_' as regra
  from colunas
  where tipo = 'date' and coluna <> 'data' and not {{ casa_padrao('coluna', '^data_.*$') }}

  union all

  select tabela, coluna, '_id sem ser inteiro' as regra
  from colunas
  where
    {{ casa_padrao('coluna', '^.*_id$') }}
    and tipo not in ({% for tipo in inteiros %}'{{ tipo }}'{% if not loop.last %}, {% endif %}{% endfor %})

  union all

  select tabela, coluna, 'coluna técnica' as regra
  from colunas
  where lower(coluna) = 'load_date'
{% for termo in proibidos %}
  union all

  select tabela, coluna, 'termo proibido: {{ termo }}' as regra
  from colunas
  where strpos(palavras, '_{{ termo }}_') > 0
{% endfor %}
  union all

  select 'nenhuma coluna encontrada' as tabela, '' as coluna, 'catálogo vazio' as regra
  from (select count(*) as total from colunas) as contagem
  where total = 0
)

select tabela, coluna, regra
from violacoes
