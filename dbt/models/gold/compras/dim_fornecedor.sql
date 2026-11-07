select
  business_entity_id as vendor_id,
  name as fornecedor,
  credit_rating,
  preferred_vendor_status,
  active_flag
from {{ source('silver', 'compras_vendor') }}
