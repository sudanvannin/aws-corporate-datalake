# 0003. Padrão de nomes da silver e da gold

- Status: aceito
- Data: 2026-11-07

## Contexto
Os nomes cresceram tarefa a tarefa, sem regra escrita:
- Na silver, a tabela junta domínio em português e origem em inglês, como `vendas_sales_order_header`.
- A gold mistura idiomas na mesma tabela, como `data_pedido` com `order_qty`.
- Datas, booleanos e valores monetários não seguem uma forma única. `line_total` não diz a moeda, e `line_total_brl` diz.

Nada foi aplicado na AWS e não há consumidores fora do repositório, então mudar agora custa só código e testes.

## Decisão
**Silver é o espelho tipado da origem. Gold é a linguagem do negócio, em português.** O domínio é um conceito de negócio e só aparece na gold.

### Silver e raw
- Tabela no Glue: `<origem>_<tabela>`, em snake_case, como `adventureworks_sales_order_header` e `bcb_ptax_cotacao`.
- Caminho no S3, nas duas camadas, sem domínio:
  - raw: `<origem>/<tabela>/load_date=AAAA-MM-DD/<arquivo>`
  - silver: `<origem>/<tabela>/dados.parquet`
  - O PTAX mantém `bcb/ptax/moeda=<M>/load_date=<D>/...` na raw e `bcb/ptax_cotacao/` na silver.
- Colunas: o nome da origem, só convertido para snake_case. O AdventureWorks fica em inglês, e o PTAX fica nos nomes do BCB.
- Coluna técnica: `load_date`.

### Gold
- Tabelas: `fct_<processo>` e `dim_<entidade>`, em português, no singular nas dimensões, sem prefixo de domínio. O domínio é a pasta `models/gold/<dominio>/`.
- Colunas: português, snake_case, só `[a-z0-9_]`, sem acento.

| Tipo | Forma | Exemplos |
|---|---|---|
| Chave | `<entidade>_id` | `pedido_id`, `item_pedido_id`, `cliente_id`, `produto_id` |
| Data | `data_<evento>` | `data_pedido`, `data_inicio`, `data_contratacao` |
| Booleano | `eh_<qualidade>` | `eh_pedido_online`, `eh_dia_util`, `eh_fim_de_semana` |
| Valor monetário | `<medida>_<moeda>` | `preco_unitario_usd`, `valor_total_usd`, `valor_total_brl` |
| Taxa de câmbio | `cambio_<de>_<para>` | `cambio_usd_brl` |
| Cotação do BCB | `cotacao_<lado>`, em BRL | `cotacao_compra`, `cotacao_venda` |
| Quantidade | `quantidade` ou `quantidade_<o quê>` | `quantidade`, `quantidade_estocada`, `quantidade_refugada` |
| Paridade do BCB | `paridade_<lado>` | `paridade_compra`, `paridade_venda` |
| Fração entre 0 e 1 | `taxa_<o quê>` | `taxa_desconto`, `taxa_comissao` |
| Valor entre 0 e 100 | `percentual_<o quê>` | `percentual_imposto` |
| Hora do dia, como texto | `hora_<evento>` | `hora_inicio`, `hora_fim` |
| Contagem de dias | `dias_<o quê>` | `dias_atraso` |
| Texto | `nome`, `nome_<o quê>`, `descricao`, `tipo_<o quê>` | `nome_categoria`, `tipo_cliente` |
| Código de moeda | `moeda`, `moeda_origem`, `moeda_destino` | ISO 4217 |

- Sem colunas técnicas, como `load_date`.

## Alternativas consideradas
| Opção | Prós | Contras | Custo estimado |
|---|---|---|---|
| Silver na origem e gold em português (escolhida) | Cada camada tem um papel claro; a gold fala a língua do projeto | Silver e gold usam idiomas diferentes | Nenhum na AWS |
| Tudo em inglês | Próximo da origem e do vocabulário técnico | Documentação e negócio em português, nomes em inglês | Nenhum na AWS |
| Tudo em português, já na silver | Um idioma só | A silver deixa de espelhar a origem, e cada tabela nova exige tradução | Nenhum na AWS |
| Manter e só documentar | Sem trabalho | A mistura de idiomas continua | Nenhum na AWS |

## Consequências
- Tabela nova da origem não exige tradução na silver, só na gold.
- Os consumidores da gold, como o Superset, o Redshift e o roteiro, mudam junto com as colunas.
- Mudar um nome da gold depois do primeiro `apply` exige uma tarefa, porque quebra consumidores.

## Critérios de verificação
- Um teste confere que toda tabela da silver no catálogo segue `<origem>_<tabela>` e que nenhum caminho da raw ou da silver tem domínio.
- Um teste dbt confere, pelo `information_schema`, que toda coluna da gold casa com `^[a-z][a-z0-9_]*$`. Também confere que colunas `boolean` começam com `eh_`, que colunas `date` começam com `data_`, e que nenhuma coluna tem nome de uma lista de termos em inglês que já existiram na gold.
- A reconciliação de ponta a ponta continua dando 121.317 linhas e R$ 588.918.697,22.
