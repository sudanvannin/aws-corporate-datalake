with cambio as (
  select data, cotacao_venda
  from {{ ref('fct_cambio_diario') }}
  where moeda = 'USD'
)

select
  detalhe.sales_order_id as pedido_id,
  detalhe.sales_order_detail_id as item_pedido_id,
  cast(pedido.order_date as date) as data_pedido,
  pedido.customer_id as cliente_id,
  pedido.territory_id as territorio_id,
  detalhe.product_id as produto_id,
  detalhe.special_offer_id as oferta_id,
  pedido.sales_person_id as vendedor_id,
  pedido.online_order_flag as eh_pedido_online,
  detalhe.order_qty as quantidade,
  detalhe.unit_price as preco_unitario_usd,
  detalhe.unit_price_discount as taxa_desconto,
  detalhe.line_total as valor_total_usd,
  cambio.cotacao_venda as cambio_usd_brl,
  {{ valor_em_brl('detalhe.line_total', 'cambio.cotacao_venda') }} as valor_total_brl
from {{ source('silver', 'adventureworks_sales_order_detail') }} as detalhe
left join {{ source('silver', 'adventureworks_sales_order_header') }} as pedido
  on pedido.sales_order_id = detalhe.sales_order_id
left join cambio
  on cambio.data = cast(pedido.order_date as date)
