-- 2006-01-01 é domingo, 2022-01-01 é sábado, 2022-01-03 é segunda, e o período tem 7.670 dias.
select 'contagem' as problema
from (
  select count(*) as dias, min(data) as primeira, max(data) as ultima
  from {{ ref('dim_data') }}
) as periodo
where dias <> 7670 or primeira <> date '2006-01-01' or ultima <> date '2026-12-31'

union all

select 'dia da semana' as problema
from {{ ref('dim_data') }}
where
  (data = date '2006-01-01' and (dia_semana_iso <> 7 or not eh_fim_de_semana))
  or (data = date '2022-01-01' and (dia_semana_iso <> 6 or not eh_fim_de_semana))
  or (data = date '2022-01-02' and (dia_semana_iso <> 7 or not eh_fim_de_semana))
  or (data = date '2022-01-03' and (dia_semana_iso <> 1 or eh_fim_de_semana))
  or eh_fim_de_semana <> (dia_semana_iso >= 6)

union all

select 'partes da data' as problema
from {{ ref('dim_data') }}
where
  data = date '2024-02-29'
  and (ano <> 2024 or trimestre <> 1 or mes <> 2 or dia <> 29 or ano_mes <> '2024-02')
