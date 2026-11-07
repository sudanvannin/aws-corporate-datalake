select
  scrap_reason_id,
  name as motivo_refugo
from {{ source('silver', 'adventureworks_scrap_reason') }}
