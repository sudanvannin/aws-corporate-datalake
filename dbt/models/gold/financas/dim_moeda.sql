select
  currency_code,
  name as moeda
from {{ source('silver', 'adventureworks_currency') }}
