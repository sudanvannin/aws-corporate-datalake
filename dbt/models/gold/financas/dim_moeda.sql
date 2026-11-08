select
  currency_code as moeda,
  name as nome
from {{ source('silver', 'adventureworks_currency') }}
