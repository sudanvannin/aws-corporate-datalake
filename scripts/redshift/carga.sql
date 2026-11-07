-- Leva a gold ao Redshift. Roda um comando por vez e pode ser reexecutado.
-- Regra do arquivo: o ponto e vírgula só aparece no fim de um comando.

create external schema if not exists gold_externo
from data catalog
database 'corp_datalake_gold'
iam_role default;

create schema if not exists demo;

drop table if exists demo.fct_vendas;

create table demo.fct_vendas
distkey(product_id)
sortkey(data_pedido)
as
select
  sales_order_id,
  sales_order_detail_id,
  data_pedido,
  territory_id,
  product_id,
  line_total_brl
from gold_externo.fct_vendas;

drop table if exists demo.dim_produto;

create table demo.dim_produto
diststyle all
as
select
  product_id,
  produto,
  categoria
from gold_externo.dim_produto;

drop table if exists demo.dim_territorio;

create table demo.dim_territorio
diststyle all
as
select
  territory_id,
  territorio
from gold_externo.dim_territorio;

drop table if exists demo.dim_data;

create table demo.dim_data
diststyle all
as
select
  data,
  ano_mes
from gold_externo.dim_data;
