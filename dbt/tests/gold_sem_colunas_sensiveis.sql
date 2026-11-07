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
-- Nenhuma coluna proibida na gold. Sem coluna nenhuma no catálogo, o teste também falha.
with colunas as (
  select table_name, lower(column_name) as coluna
  from information_schema.columns
  where table_schema = '{{ target.schema }}'
)

select table_name, coluna
from colunas
where coluna in (
  'national_id_number',
  'login_id',
  'birth_date',
  'marital_status',
  'credit_card_id',
  'credit_card_approval_code'
)

union all

select 'nenhuma coluna encontrada' as table_name, '' as coluna
from (select count(*) as total from colunas) as contagem
where total = 0
