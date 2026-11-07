select
  sales_tax_rate_id,
  state_province_id,
  tax_type,
  tax_rate,
  name as aliquota
from {{ source('silver', 'adventureworks_sales_tax_rate') }}
