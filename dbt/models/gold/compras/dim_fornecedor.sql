select
  business_entity_id as fornecedor_id,
  name as nome,
  credit_rating as classificacao_credito,
  preferred_vendor_status as eh_preferencial,
  active_flag as eh_ativo
from {{ source('silver', 'adventureworks_vendor') }}
