select
  shift_id as turno_id,
  name as nome,
  start_time as hora_inicio,
  end_time as hora_fim
from {{ source('silver', 'adventureworks_shift') }}
