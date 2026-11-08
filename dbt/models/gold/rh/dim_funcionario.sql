with lotacao_atual as (
  select business_entity_id, department_id
  from {{ source('silver', 'adventureworks_employee_department_history') }}
  where end_date is null
)

select
  funcionario.business_entity_id as funcionario_id,
  funcionario.job_title as cargo,
  funcionario.hire_date as data_contratacao,
  case when funcionario.current_flag then 'ativo' else 'inativo' end as situacao,
  lotacao_atual.department_id as departamento_id,
  departamento.name as nome_departamento_atual
from {{ source('silver', 'adventureworks_employee') }} as funcionario
left join lotacao_atual
  on lotacao_atual.business_entity_id = funcionario.business_entity_id
left join {{ source('silver', 'adventureworks_department') }} as departamento
  on departamento.department_id = lotacao_atual.department_id
