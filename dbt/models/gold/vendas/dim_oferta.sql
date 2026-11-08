select
  special_offer_id as oferta_id,
  description as descricao,
  discount_pct as taxa_desconto,
  type as tipo_oferta,
  category as nome_categoria,
  cast(start_date as date) as data_inicio,
  cast(end_date as date) as data_fim,
  min_qty as quantidade_minima,
  max_qty as quantidade_maxima
from {{ source('silver', 'adventureworks_special_offer') }}
