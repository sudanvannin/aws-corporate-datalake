select
  sales_tax_rate_id as aliquota_id,
  state_province_id as estado_id,
  tax_type as tipo_imposto,
  tax_rate as percentual_imposto,
  name as nome
from {{ source('silver', 'adventureworks_sales_tax_rate') }}
