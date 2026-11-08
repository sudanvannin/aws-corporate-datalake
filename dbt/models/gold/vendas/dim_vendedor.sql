select
  business_entity_id as vendedor_id,
  territory_id as territorio_id,
  sales_quota as cota_vendas_usd,
  commission_pct as taxa_comissao
from {{ source('silver', 'adventureworks_sales_person') }}
