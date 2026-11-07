-- Consultas da demonstração, só de leitura. Também rodam em DuckDB, no teste local.
-- Regra do arquivo: o ponto e vírgula só aparece no fim de um comando.

-- Receita em BRL por mês
select
  d.ano_mes as mes,
  sum(f.line_total_brl) as receita_brl
from demo.fct_vendas as f
join demo.dim_data as d
  on d.data = f.data_pedido
group by d.ano_mes
order by d.ano_mes;

-- Receita em BRL por categoria
select
  p.categoria,
  sum(f.line_total_brl) as receita_brl
from demo.fct_vendas as f
join demo.dim_produto as p
  on p.product_id = f.product_id
group by p.categoria
order by receita_brl desc, p.categoria;

-- Receita em BRL por território
select
  t.territorio,
  sum(f.line_total_brl) as receita_brl
from demo.fct_vendas as f
left join demo.dim_territorio as t
  on t.territory_id = f.territory_id
group by t.territorio
order by receita_brl desc, t.territorio;

-- As 10 maiores receitas por produto
select
  p.product_id,
  p.produto,
  sum(f.line_total_brl) as receita_brl
from demo.fct_vendas as f
join demo.dim_produto as p
  on p.product_id = f.product_id
group by p.product_id, p.produto
order by receita_brl desc, p.product_id
limit 10;

-- Reconciliação
select
  count(*) as linhas,
  sum(line_total_brl) as receita_brl
from demo.fct_vendas;
