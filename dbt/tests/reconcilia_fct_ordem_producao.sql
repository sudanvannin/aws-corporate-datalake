-- A gold tem de ter as mesmas linhas da silver.
select gold.linhas as linhas_gold, silver.linhas as linhas_silver
from (select count(*) as linhas from {{ ref('fct_ordem_producao') }}) as gold
cross join (select count(*) as linhas from {{ source('silver', 'adventureworks_work_order') }}) as silver
where gold.linhas <> silver.linhas
