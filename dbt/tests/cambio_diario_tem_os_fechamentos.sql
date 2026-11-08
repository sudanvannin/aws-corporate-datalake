-- Todo dia com boletim Fechamento é dia útil, com o valor do maior data_hora_cotacao do dia.
with ultimo as (
  select
    moeda,
    data_cotacao as data,
    max(data_hora_cotacao) as data_hora
  from {{ source('silver', 'bcb_ptax_cotacao') }}
  where tipo_boletim = 'Fechamento'
  group by moeda, data_cotacao
),

esperado as (
  select ultimo.moeda, ultimo.data, silver.cotacao_venda
  from ultimo
  inner join {{ source('silver', 'bcb_ptax_cotacao') }} as silver
    on
      silver.moeda = ultimo.moeda
      and silver.data_hora_cotacao = ultimo.data_hora
      and silver.tipo_boletim = 'Fechamento'
)

select esperado.moeda, esperado.data
from esperado
left join {{ ref('fct_cambio_diario') }} as gold
  on gold.moeda = esperado.moeda and gold.data = esperado.data
where
  gold.moeda is null
  or not gold.eh_dia_util
  or gold.cotacao_venda <> esperado.cotacao_venda
