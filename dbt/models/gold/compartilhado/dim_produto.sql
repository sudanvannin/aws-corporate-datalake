select
  produto.product_id as produto_id,
  produto.name as nome,
  produto.product_number as codigo,
  produto.color as cor,
  produto.standard_cost as custo_padrao_usd,
  produto.list_price as preco_lista_usd,
  produto.make_flag as eh_fabricado,
  produto.finished_goods_flag as eh_produto_acabado,
  coalesce(subcategoria.name, 'Sem categoria') as nome_subcategoria,
  coalesce(categoria.name, 'Sem categoria') as nome_categoria
from {{ source('silver', 'adventureworks_product') }} as produto
left join {{ source('silver', 'adventureworks_product_subcategory') }} as subcategoria
  on subcategoria.product_subcategory_id = produto.product_subcategory_id
left join {{ source('silver', 'adventureworks_product_category') }} as categoria
  on categoria.product_category_id = subcategoria.product_category_id
