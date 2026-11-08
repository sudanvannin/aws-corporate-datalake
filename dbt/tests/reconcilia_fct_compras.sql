-- A gold tem de ter as mesmas linhas e o mesmo total da silver.
select gold.linhas as linhas_gold, silver.linhas as linhas_silver
from (select count(*) as linhas, sum(valor_total_usd) as soma from {{ ref('fct_compras') }}) as gold
cross join (select count(*) as linhas, sum(line_total) as soma from {{ source('silver', 'adventureworks_purchase_order_detail') }}) as silver
where gold.linhas <> silver.linhas or gold.soma <> silver.soma
