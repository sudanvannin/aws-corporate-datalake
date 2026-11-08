with cambio as (
  select data, cotacao_venda
  from {{ ref('fct_cambio_diario') }}
  where moeda = 'USD'
)

select
  detalhe.purchase_order_id as ordem_compra_id,
  detalhe.purchase_order_detail_id as item_ordem_compra_id,
  cast(pedido.order_date as date) as data_pedido,
  pedido.vendor_id as fornecedor_id,
  pedido.ship_method_id as metodo_envio_id,
  pedido.employee_id as funcionario_id,
  detalhe.product_id as produto_id,
  detalhe.order_qty as quantidade_pedida,
  detalhe.received_qty as quantidade_recebida,
  detalhe.rejected_qty as quantidade_rejeitada,
  detalhe.stocked_qty as quantidade_estocada,
  detalhe.unit_price as preco_unitario_usd,
  detalhe.line_total as valor_total_usd,
  cambio.cotacao_venda as cambio_usd_brl,
  {{ valor_em_brl('detalhe.line_total', 'cambio.cotacao_venda') }} as valor_total_brl
from {{ source('silver', 'adventureworks_purchase_order_detail') }} as detalhe
left join {{ source('silver', 'adventureworks_purchase_order_header') }} as pedido
  on pedido.purchase_order_id = detalhe.purchase_order_id
left join cambio
  on cambio.data = cast(pedido.order_date as date)
