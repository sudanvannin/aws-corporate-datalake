# 0014. Gold em português

- Papel: data-engineer
- Fase do README: 4

## Objetivo
Aplicar o ADR 0003 à gold e aos seus consumidores: todas as colunas em português, no padrão do ADR, garantido por teste, sem mudar nenhum valor.

## Escopo
- `dbt/models/gold/`, `dbt/tests/` e `dbt/macros/`
- `local/superset/dashboards/`, só os nomes de colunas e a SQL do dataset virtual
- `scripts/redshift/carga.sql`, `scripts/redshift/consultas.sql`, `scripts/rodar-demo-redshift.sh` e `scripts/testar_redshift_local.py`
- `scripts/testar-dbt-local.sh` e `scripts/testar-superset-local.sh`, só se citarem colunas
- `tests/`: os testes que citam colunas da gold
- `README.md`: exemplos com colunas da gold
- Esta tarefa e o ADR 0003 são do arquiteto: não os altere

## Fora do escopo
- Silver, `src/` e `infra/`.
- Nomes das tabelas da gold: eles já seguem o padrão.
- `docs/primeira-execucao.md`, que é do arquiteto.

## Contratos

### Mapeamento obrigatório
As colunas abaixo têm o nome definido aqui. As que não aparecem seguem as regras do ADR 0003. Todas as colunas renomeadas por você vão para uma tabela no relatório.

| Modelo | Antes | Depois |
|---|---|---|
| todos | `product_id`, `customer_id`, `territory_id`, `special_offer_id`, `sales_person_id`, `vendor_id`, `ship_method_id`, `employee_id`, `department_id`, `shift_id`, `scrap_reason_id`, `store_id`, `person_id`, `state_province_id` | `produto_id`, `cliente_id`, `territorio_id`, `oferta_id`, `vendedor_id`, `fornecedor_id`, `metodo_envio_id`, `funcionario_id`, `departamento_id`, `turno_id`, `motivo_refugo_id`, `loja_id`, `pessoa_id`, `estado_id` |
| `fct_vendas` | `sales_order_id`, `sales_order_detail_id`, `online_order_flag`, `order_qty`, `unit_price`, `unit_price_discount`, `line_total`, `line_total_brl` | `pedido_id`, `item_pedido_id`, `eh_pedido_online`, `quantidade`, `preco_unitario_usd`, `taxa_desconto`, `valor_total_usd`, `valor_total_brl` |
| `fct_compras` | `purchase_order_id`, `purchase_order_detail_id`, `order_qty`, `received_qty`, `rejected_qty`, `stocked_qty`, `unit_price`, `line_total`, `line_total_brl` | `ordem_compra_id`, `item_ordem_compra_id`, `quantidade_pedida`, `quantidade_recebida`, `quantidade_rejeitada`, `quantidade_estocada`, `preco_unitario_usd`, `valor_total_usd`, `valor_total_brl` |
| `fct_ordem_producao` | `work_order_id`, `order_qty`, `stocked_qty`, `scrapped_qty`, `dias_de_atraso` | `ordem_producao_id`, `quantidade_pedida`, `quantidade_estocada`, `quantidade_refugada`, `dias_atraso` |
| `fct_salario` | `rate_change_date`, `rate`, `pay_frequency` | `data_alteracao`, `valor_hora_usd`, `frequencia_pagamento` |
| `fct_lotacao` | `start_date`, `end_date` | `data_inicio`, `data_fim` |
| `fct_cambio_diario` | `dia_util` | `eh_dia_util` |
| `fct_cambio_adventureworks` | `currency_rate_id`, `currency_rate_date`, `from_currency_code`, `to_currency_code`, `average_rate`, `end_of_day_rate` | `taxa_cambio_id`, `data_cambio`, `moeda_origem`, `moeda_destino`, `cambio_medio`, `cambio_fechamento` |
| `dim_data` | `fim_de_semana` | `eh_fim_de_semana` |
| `dim_produto` | `produto`, `product_number`, `standard_cost`, `list_price`, `make_flag`, `finished_goods_flag`, `subcategoria`, `categoria` | `nome`, `codigo`, `custo_padrao_usd`, `preco_lista_usd`, `eh_fabricado`, `eh_produto_acabado`, `nome_subcategoria`, `nome_categoria` |
| `dim_territorio` | `territorio`, `country_region_code`, `grupo` | `nome`, `codigo_pais`, `nome_grupo` |
| `dim_vendedor` | `sales_quota`, `commission_pct` | `cota_vendas_usd`, `taxa_comissao` |
| `dim_oferta` | `discount_pct`, `min_qty`, `max_qty` | `taxa_desconto`, `quantidade_minima`, `quantidade_maxima` |
| `dim_aliquota` | `sales_tax_rate_id`, `tax_type`, `tax_rate` | `aliquota_id`, `tipo_imposto`, `percentual_imposto` |
| `dim_moeda` | `currency_code` | `moeda` |
| `dim_turno` | `start_time`, `end_time` | `hora_inicio`, `hora_fim` |

Confira os valores antes de dar o nome final: `taxa_` vale só para frações entre 0 e 1, e `percentual_` para valores entre 0 e 100. Se os dados reais contrariarem a tabela, como uma `taxa_` com valor 14, relate e use o nome correto pela regra.

### Teste do padrão
`dbt/tests/gold_segue_o_padrao_de_nomes.sql`, depois de todos os modelos e pelo `information_schema`, falha se uma coluna da gold:
- não casar com `^[a-z][a-z0-9_]*$`;
- for `boolean` sem começar com `eh_`;
- for `date` sem ser `data` nem começar com `data_`;
- terminar em `_id` sem ser inteiro;
- estiver numa lista de termos proibidos que existiram na gold: `order`, `qty`, `line_total`, `unit_price`, `flag`, `rate`, `currency`, `customer`, `product`, `territory`, `vendor`, `employee`, `start_date`, `end_date` e `pct`.

O teste precisa funcionar no DuckDB e no Athena.

### Consumidores
- **Superset:** os YAMLs do dashboard usam os novos nomes, e o teste continua reconciliando R$ 588.918.697,22 nos quatro gráficos.
- **Redshift:** `carga.sql` e `consultas.sql` usam os novos nomes, e o executor reconcilia `count(*)` e `sum(valor_total_brl)`.

## Critérios de aceitação
1. `scripts/testar-dbt-local.sh` termina com `DBT_LOCAL_OK`, as mesmas contagens, e o teste do padrão passando. Mostre também que o teste do padrão falha se uma coluna voltar a se chamar `order_qty`.
2. `scripts/testar-superset-local.sh`, com o daemon ligado, termina com `SUPERSET_LOCAL_OK` e a mesma reconciliação.
3. `scripts/testar-redshift-local.sh` termina com `REDSHIFT_LOCAL_OK`, com 121.317 linhas e R$ 588.918.697,22.
4. `.venv/Scripts/python -m pytest` passa.
5. `git grep -nwE "order_qty|line_total|line_total_brl|unit_price|online_order_flag|sales_order_id|customer_id|product_id" -- local/superset scripts/redshift scripts/rodar-demo-redshift.sh scripts/testar_redshift_local.py` não encontra nada. Esses consumidores só leem a gold. Nos modelos dbt, os nomes da origem continuam valendo nas colunas lidas da silver, e quem garante a gold é o teste do padrão.
6. `git diff --name-only main...HEAD` lista só arquivos do escopo, mais a tarefa, no commit do arquiteto. `git status --short` termina vazio.
