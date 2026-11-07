select
  special_offer_id,
  description as descricao,
  discount_pct,
  type as tipo,
  category as categoria,
  cast(start_date as date) as data_inicio,
  cast(end_date as date) as data_fim,
  min_qty,
  max_qty
from {{ source('silver', 'adventureworks_special_offer') }}
