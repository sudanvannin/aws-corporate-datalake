-- Consultas da demonstração, só de leitura. Também rodam em DuckDB, no teste local.
-- Regra do arquivo: o ponto e vírgula só aparece no fim de um comando.

-- Receita em BRL por mês
select
  d.ano_mes as mes,
  sum(f.valor_total_brl) as receita_brl
from demo.fct_vendas as f
join demo.dim_data as d
  on d.data = f.data_pedido
group by d.ano_mes
order by d.ano_mes;

-- Receita em BRL por categoria
select
  p.nome_categoria as categoria,
  sum(f.valor_total_brl) as receita_brl
from demo.fct_vendas as f
join demo.dim_produto as p
  on p.produto_id = f.produto_id
group by p.nome_categoria
order by receita_brl desc, p.nome_categoria;

-- Receita em BRL por território
select
  t.nome as territorio,
  sum(f.valor_total_brl) as receita_brl
from demo.fct_vendas as f
left join demo.dim_territorio as t
  on t.territorio_id = f.territorio_id
group by t.nome
order by receita_brl desc, t.nome;

-- As 10 maiores receitas por produto
select
  p.produto_id,
  p.nome as produto,
  sum(f.valor_total_brl) as receita_brl
from demo.fct_vendas as f
join demo.dim_produto as p
  on p.produto_id = f.produto_id
group by p.produto_id, p.nome
order by receita_brl desc, p.produto_id
limit 10;

-- Reconciliação
select
  count(*) as linhas,
  sum(valor_total_brl) as receita_brl
from demo.fct_vendas;
