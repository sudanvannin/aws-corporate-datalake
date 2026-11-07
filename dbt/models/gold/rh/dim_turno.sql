select
  shift_id,
  name as turno,
  start_time,
  end_time
from {{ source('silver', 'adventureworks_shift') }}
