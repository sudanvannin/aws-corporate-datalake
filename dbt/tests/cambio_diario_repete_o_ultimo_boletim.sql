-- Dia sem boletim repete o dia anterior. Dia útil é a própria origem, e o dia sem boletim não é.
with comparado as (
  select
    moeda,
    data,
    eh_dia_util,
    data_cotacao_origem,
    cotacao_venda,
    cotacao_compra,
    lag(cotacao_venda) over (partition by moeda order by data) as venda_anterior,
    lag(cotacao_compra) over (partition by moeda order by data) as compra_anterior,
    lag(data_cotacao_origem) over (partition by moeda order by data) as origem_anterior
  from {{ ref('fct_cambio_diario') }}
)

select moeda, data
from comparado
where
  (eh_dia_util and data_cotacao_origem <> data)
  or (
    not eh_dia_util
    and (
      data_cotacao_origem >= data
      or data_cotacao_origem <> origem_anterior
      or cotacao_venda <> venda_anterior
      or cotacao_compra <> compra_anterior
    )
  )
