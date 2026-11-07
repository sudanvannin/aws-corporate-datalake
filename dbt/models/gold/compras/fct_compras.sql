with cambio as (
  select data, cotacao_venda
  from {{ ref('fct_cambio_diario') }}
  where moeda = 'USD'
)

select
  detalhe.purchase_order_id,
  detalhe.purchase_order_detail_id,
  cast(pedido.order_date as date) as data_pedido,
  pedido.vendor_id,
  pedido.ship_method_id,
  pedido.employee_id,
  detalhe.product_id,
  detalhe.order_qty,
  detalhe.received_qty,
  detalhe.rejected_qty,
  detalhe.stocked_qty,
  detalhe.unit_price,
  detalhe.line_total,
  cambio.cotacao_venda as cambio_usd_brl,
  {{ valor_em_brl('detalhe.line_total', 'cambio.cotacao_venda') }} as line_total_brl
from {{ source('silver', 'adventureworks_purchase_order_detail') }} as detalhe
left join {{ source('silver', 'adventureworks_purchase_order_header') }} as pedido
  on pedido.purchase_order_id = detalhe.purchase_order_id
left join cambio
  on cambio.data = cast(pedido.order_date as date)
