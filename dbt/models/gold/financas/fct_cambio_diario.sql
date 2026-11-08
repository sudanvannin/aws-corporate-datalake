with boletins as (
  select
    moeda,
    data_cotacao,
    cotacao_compra,
    cotacao_venda,
    paridade_compra,
    paridade_venda,
    row_number() over (
      partition by moeda, data_cotacao
      order by data_hora_cotacao desc
    ) as ordem
  from {{ source('silver', 'bcb_ptax_cotacao') }}
  where tipo_boletim = 'Fechamento'
),

fechamentos as (
  select * from boletins where ordem = 1
),

limites as (
  select moeda, min(data_cotacao) as primeira, max(data_cotacao) as ultima
  from fechamentos
  group by moeda
),

dias as (
  select limites.moeda, calendario.data
  from limites
  inner join {{ ref('dim_data') }} as calendario
    on calendario.data between limites.primeira and limites.ultima
),

-- As datas crescem, então o máximo acumulado é o último dia com boletim, sem IGNORE NULLS,
-- cuja sintaxe difere entre DuckDB e Trino.
com_origem as (
  select
    dias.moeda,
    dias.data,
    max(fechamentos.data_cotacao) over (
      partition by dias.moeda
      order by dias.data
      rows between unbounded preceding and current row
    ) as data_cotacao_origem
  from dias
  left join fechamentos
    on fechamentos.moeda = dias.moeda and fechamentos.data_cotacao = dias.data
)

select
  com_origem.moeda,
  com_origem.data,
  fechamentos.cotacao_compra,
  fechamentos.cotacao_venda,
  fechamentos.paridade_compra,
  fechamentos.paridade_venda,
  com_origem.data_cotacao_origem,
  com_origem.data = com_origem.data_cotacao_origem as eh_dia_util
from com_origem
inner join fechamentos
  on
    fechamentos.moeda = com_origem.moeda
    and fechamentos.data_cotacao = com_origem.data_cotacao_origem
