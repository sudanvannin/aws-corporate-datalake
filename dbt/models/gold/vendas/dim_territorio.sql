select
  territory_id,
  name as territorio,
  country_region_code,
  territory_group as grupo
from {{ source('silver', 'vendas_sales_territory') }}
