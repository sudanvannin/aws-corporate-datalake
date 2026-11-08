select
  work_order_id as ordem_producao_id,
  cast(start_date as date) as data_inicio,
  cast(end_date as date) as data_fim,
  cast(due_date as date) as data_prevista,
  product_id as produto_id,
  scrap_reason_id as motivo_refugo_id,
  order_qty as quantidade_pedida,
  stocked_qty as quantidade_estocada,
  scrapped_qty as quantidade_refugada,
  cast(date_diff('day', cast(due_date as date), cast(end_date as date)) as integer) as dias_atraso
from {{ source('silver', 'adventureworks_work_order') }}
