with datas as (
  select cast(data as date) as data
  from {{ sequencia_de_datas('2006-01-01', '2026-12-31') }}
)

select
  data,
  cast(extract(year from data) as integer) as ano,
  cast(extract(quarter from data) as integer) as trimestre,
  cast(extract(month from data) as integer) as mes,
  cast(extract(day from data) as integer) as dia,
  substr(cast(data as varchar), 1, 7) as ano_mes,
  cast({{ dia_semana_iso('data') }} as integer) as dia_semana_iso,
  {{ dia_semana_iso('data') }} >= 6 as eh_fim_de_semana
from datas
