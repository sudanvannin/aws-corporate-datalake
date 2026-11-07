select
  work_order_id,
  cast(start_date as date) as data_inicio,
  cast(end_date as date) as data_fim,
  cast(due_date as date) as data_prevista,
  product_id,
  scrap_reason_id,
  order_qty,
  stocked_qty,
  scrapped_qty,
  cast(date_diff('day', cast(due_date as date), cast(end_date as date)) as integer) as dias_de_atraso
from {{ source('silver', 'adventureworks_work_order') }}
