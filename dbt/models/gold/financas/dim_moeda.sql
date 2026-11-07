select
  currency_code,
  name as moeda
from {{ source('silver', 'financas_currency') }}
