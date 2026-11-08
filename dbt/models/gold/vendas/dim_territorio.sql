select
  territory_id as territorio_id,
  name as nome,
  country_region_code as codigo_pais,
  territory_group as nome_grupo
from {{ source('silver', 'adventureworks_sales_territory') }}
