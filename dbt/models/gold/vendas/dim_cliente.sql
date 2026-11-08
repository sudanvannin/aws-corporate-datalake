select
  customer_id as cliente_id,
  territory_id as territorio_id,
  store_id as loja_id,
  person_id as pessoa_id,
  case when store_id is not null then 'loja' else 'pessoa' end as tipo_cliente
from {{ source('silver', 'adventureworks_customer') }}
