select
  business_entity_id as funcionario_id,
  cast(rate_change_date as date) as data_alteracao,
  rate as valor_hora_usd,
  pay_frequency as frequencia_pagamento
from {{ source('silver', 'adventureworks_employee_pay_history') }}
