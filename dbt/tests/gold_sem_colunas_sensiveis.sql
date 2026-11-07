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
