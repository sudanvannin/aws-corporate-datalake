-- dim_data começa antes do PTAX, mas o câmbio de cada moeda só começa na primeira cotação.
select gold.moeda, gold.primeira, silver.primeira as primeira_cotacao
from (
  select moeda, min(data) as primeira
  from {{ ref('fct_cambio_diario') }}
  group by moeda
) as gold
inner join (
  select moeda, min(data_cotacao) as primeira
  from {{ source('silver', 'bcb_ptax_cotacao') }}
  where tipo_boletim = 'Fechamento'
  group by moeda
) as silver
  on silver.moeda = gold.moeda
where gold.primeira <> silver.primeira
