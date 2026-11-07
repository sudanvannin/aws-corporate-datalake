select
  customer_id,
  territory_id,
  store_id,
  person_id,
  case when store_id is not null then 'loja' else 'pessoa' end as tipo_cliente
from {{ source('silver', 'adventureworks_customer') }}
