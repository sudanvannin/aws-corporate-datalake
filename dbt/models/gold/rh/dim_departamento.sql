select
  department_id,
  name as departamento,
  group_name as grupo
from {{ source('silver', 'adventureworks_department') }}
