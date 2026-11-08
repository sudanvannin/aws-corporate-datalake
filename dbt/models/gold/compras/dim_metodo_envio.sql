select
  ship_method_id as metodo_envio_id,
  name as nome,
  ship_base as valor_base_usd,
  ship_rate as valor_por_libra_usd
from {{ source('silver', 'adventureworks_ship_method') }}
