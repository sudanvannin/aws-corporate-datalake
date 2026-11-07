select
  ship_method_id,
  name as metodo_envio,
  ship_base,
  ship_rate
from {{ source('silver', 'adventureworks_ship_method') }}
