select
  business_entity_id as sales_person_id,
  territory_id,
  sales_quota,
  commission_pct
from {{ source('silver', 'adventureworks_sales_person') }}
