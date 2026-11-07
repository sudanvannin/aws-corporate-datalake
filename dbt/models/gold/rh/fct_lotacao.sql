select
  business_entity_id as employee_id,
  department_id,
  shift_id,
  start_date,
  end_date
from {{ source('silver', 'rh_employee_department_history') }}
