select
  produto.product_id,
  produto.name as produto,
  produto.product_number,
  produto.color as cor,
  produto.standard_cost,
  produto.list_price,
  produto.make_flag,
  produto.finished_goods_flag,
  coalesce(subcategoria.name, 'Sem categoria') as subcategoria,
  coalesce(categoria.name, 'Sem categoria') as categoria
from {{ source('silver', 'adventureworks_product') }} as produto
left join {{ source('silver', 'adventureworks_product_subcategory') }} as subcategoria
  on subcategoria.product_subcategory_id = produto.product_subcategory_id
left join {{ source('silver', 'adventureworks_product_category') }} as categoria
  on categoria.product_category_id = subcategoria.product_category_id
