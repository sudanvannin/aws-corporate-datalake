-- Leva a gold ao Redshift. Roda um comando por vez e pode ser reexecutado.
-- Regra do arquivo: o ponto e vírgula só aparece no fim de um comando.

create external schema if not exists gold_externo
from data catalog
database 'corp_datalake_gold'
iam_role default;

create schema if not exists demo;

drop table if exists demo.fct_vendas;

create table demo.fct_vendas
distkey(produto_id)
sortkey(data_pedido)
as
select
  pedido_id,
  item_pedido_id,
  data_pedido,
  territorio_id,
  produto_id,
  valor_total_brl
from gold_externo.fct_vendas;

drop table if exists demo.dim_produto;

create table demo.dim_produto
diststyle all
as
select
  produto_id,
  nome,
  nome_categoria
from gold_externo.dim_produto;

drop table if exists demo.dim_territorio;

create table demo.dim_territorio
diststyle all
as
select
  territorio_id,
  nome
from gold_externo.dim_territorio;

drop table if exists demo.dim_data;

create table demo.dim_data
diststyle all
as
select
  data,
  ano_mes
from gold_externo.dim_data;
