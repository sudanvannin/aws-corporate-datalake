select
  business_entity_id as employee_id,
  cast(rate_change_date as date) as rate_change_date,
  rate,
  pay_frequency
from {{ source('silver', 'rh_employee_pay_history') }}
