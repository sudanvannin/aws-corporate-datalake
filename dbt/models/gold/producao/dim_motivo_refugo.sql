select
  scrap_reason_id,
  name as motivo_refugo
from {{ source('silver', 'producao_scrap_reason') }}
