select
  business_entity_id as funcionario_id,
  department_id as departamento_id,
  shift_id as turno_id,
  start_date as data_inicio,
  end_date as data_fim
from {{ source('silver', 'adventureworks_employee_department_history') }}
