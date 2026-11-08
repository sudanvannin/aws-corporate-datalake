select
  currency_rate_id as taxa_cambio_id,
  cast(currency_rate_date as date) as data_cambio,
  from_currency_code as moeda_origem,
  to_currency_code as moeda_destino,
  average_rate as cambio_medio,
  end_of_day_rate as cambio_fechamento
from {{ source('silver', 'adventureworks_currency_rate') }}
