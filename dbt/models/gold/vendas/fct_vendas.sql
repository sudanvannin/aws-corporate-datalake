with cambio as (
  select data, cotacao_venda
  from {{ ref('fct_cambio_diario') }}
  where moeda = 'USD'
)

select
  detalhe.sales_order_id,
  detalhe.sales_order_detail_id,
  cast(pedido.order_date as date) as data_pedido,
  pedido.customer_id,
  pedido.territory_id,
  detalhe.product_id,
  detalhe.special_offer_id,
  pedido.sales_person_id,
  pedido.online_order_flag,
  detalhe.order_qty,
  detalhe.unit_price,
  detalhe.unit_price_discount,
  detalhe.line_total,
  cambio.cotacao_venda as cambio_usd_brl,
  {{ valor_em_brl('detalhe.line_total', 'cambio.cotacao_venda') }} as line_total_brl
from {{ source('silver', 'adventureworks_sales_order_detail') }} as detalhe
left join {{ source('silver', 'adventureworks_sales_order_header') }} as pedido
  on pedido.sales_order_id = detalhe.sales_order_id
left join cambio
  on cambio.data = cast(pedido.order_date as date)
