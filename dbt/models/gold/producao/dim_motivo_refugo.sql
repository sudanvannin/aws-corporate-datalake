select
  scrap_reason_id as motivo_refugo_id,
  name as nome
from {{ source('silver', 'adventureworks_scrap_reason') }}
