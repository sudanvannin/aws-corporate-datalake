-- Cada moeda tem exatamente um dia por data entre a primeira e a última.
select moeda, primeira, ultima, dias
from (
  select moeda, min(data) as primeira, max(data) as ultima, count(*) as dias
  from {{ ref('fct_cambio_diario') }}
  group by moeda
) as por_moeda
where dias <> date_diff('day', primeira, ultima) + 1
