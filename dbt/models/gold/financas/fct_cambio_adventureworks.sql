select
  currency_rate_id,
  cast(currency_rate_date as date) as currency_rate_date,
  from_currency_code,
  to_currency_code,
  average_rate,
  end_of_day_rate
from {{ source('silver', 'adventureworks_currency_rate') }}
