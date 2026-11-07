select
  territory_id,
  name as territorio,
  country_region_code,
  territory_group as grupo
from {{ source('silver', 'adventureworks_sales_territory') }}
