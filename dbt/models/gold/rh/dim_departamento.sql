select
  department_id as departamento_id,
  name as nome,
  group_name as nome_grupo
from {{ source('silver', 'adventureworks_department') }}
