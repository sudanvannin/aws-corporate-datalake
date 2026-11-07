# 0005. Job Spark da silver de vendas

- Papel: data-engineer
- Fase do README: 4

## Objetivo
Ter o job Glue Spark que leva `SalesOrderHeader` e `SalesOrderDetail` da raw à silver, com os mesmos contrato, regras, caminhos, quarentena e catálogo da Lambda, e provar a equivalência com os arquivos reais no container do Glue.

## Escopo
- `src/datalake/vendas_spark.py`: a transformação e a publicação do job
- `src/glue_jobs/vendas_silver.py`: entrada fina do Glue, que só lê os argumentos e chama o módulo acima
- `src/datalake/transformacao.py`: só para extrair o que for preciso reaproveitar, sem mudar o comportamento
- `local/glue/testar_vendas.py`: teste no container
- `scripts/testar-spark-local.sh`
- `tests/test_vendas_spark.py`
- `tests/fixtures/`: amostras pequenas de vendas
- Esta tarefa é do arquiteto: não a altere

## Fora do escopo
- Terraform, Step Functions e o recurso do job: é a tarefa seguinte.
- Mudar regras da silver ou contratos existentes.
- `pyspark` no `.venv`: ele só existe no container.

## Contratos

### Regras
As regras são as da tarefa 0003, sem cópia: conversão de valores e rejeição usam as mesmas funções da Lambda. O executor não pode depender de `boto3`. Por isso, as regras puras ficam em `datalake/regras.py`, que entra no escopo, e a Lambda importa de lá.

Decisão do arquiteto depois da entrega: o Parquet do Spark e o da Lambda podem diferir nestes metadados, com valores iguais. O Spark grava `TIMESTAMP(MILLIS,true)`, e a Lambda grava milissegundos sem fuso. O Spark grava tudo como `optional`, e a Lambda grava `required` nas colunas não anuláveis. A leitura dos horários no Athena fica para conferir na primeira consulta real.

### Argumentos do job
`--TABELA` (`SalesOrderHeader` ou `SalesOrderDetail`), `--LOAD_DATE`, `--BUCKET_RAW`, `--BUCKET_SILVER` e `--GLUE_DATABASE_SILVER`. Lidos com `awsglue.utils.getResolvedOptions`. O job termina com falha em caso de argumento inválido e tabela fora de `TABELAS_SPARK`.

### Leitura
- Origem: `chave_tabela(tabela, load_date)` na raw. O arquivo é lido em bytes, não com `spark.read.text`, que troca UTF-8 inválido em silêncio. Depois de dividir em linhas por LF, a posição de cada linha vem do arquivo, a partir de 1, e a conversão é distribuída entre partições.
- Objeto ausente é falha.

### Duplicatas
A primeira linha, pela posição no arquivo, fica. As outras vão para a quarentena com o motivo `duplicata`, como na Lambda.

### Publicação
1. Se `rejeitadas` for maior que zero, grava a quarentena em `_quarentena/adventureworks/<tabela_em_snake_case>/load_date=AAAA-MM-DD/rejeitadas.jsonl`. Sem rejeições, apaga a anterior.
2. Acima de 1% ou com zero linhas, termina em falha, sem Parquet novo e sem catálogo.
3. Escreve com `coalesce(1)` em `_tmp/adventureworks/<tabela_em_snake_case>/load_date=AAAA-MM-DD/`, limpando antes o que houver nesse prefixo. O Parquet usa Snappy, `spark.sql.parquet.outputTimestampType=TIMESTAMP_MILLIS` e os mesmos tipos e nomes do contrato, com `load_date`.
4. Copia o único arquivo `part-*` para `adventureworks/vendas/<tabela_em_snake_case>/dados.parquet`, com `CopyObject`, e apaga o prefixo temporário. Mais de um `part-*` é falha.
5. Registra a tabela no catálogo pela mesma função da Lambda, depois do passo 4.

A tabela do Glue nunca aponta para `_tmp/`.

A publicação (passos 1, 2, 4 e 5) não importa `pyspark`, para ser testada com `mock_aws` no `.venv`.

### Saída
O job imprime uma linha JSON com `tabela_glue`, `bucket`, `key`, `lidas`, `gravadas` e `rejeitadas`.

### Teste no container
`scripts/testar-spark-local.sh`:
- Mesmas regras de `scripts/smoke-local.sh`: `set -euo pipefail`, qualquer diretório do repositório e mensagem clara sem daemon.
- Baixa os dois arquivos reais do commit fixado para `data/vendas/`, já ignorado pelo Git, se ainda não estiverem lá.
- Roda `local/glue/testar_vendas.py` no serviço `glue` do compose, sem credenciais reais e sem S3, usando caminhos locais.

`local/glue/testar_vendas.py`, com caminhos locais:
- Com fixture pequena: confere rejeições, a duplicata que mantém a primeira linha e o Parquet lido de volta.
- Com os arquivos reais: `lidas` igual ao número de linhas, zero rejeições, 31.465 linhas em `SalesOrderHeader` e 121.317 em `SalesOrderDetail`, se o arquivo confirmar esses números. Se não confirmar, relate.
- Paridade: para cada tabela real, as linhas do Parquet do Spark são iguais, valor a valor e com o mesmo tipo lógico, às de `transformar_tabela` no mesmo arquivo.
- Termina imprimindo `SPARK_VENDAS_OK` e com código diferente de zero em qualquer falha.

## Critérios de aceitação
1. `.venv/Scripts/python -m pytest` passa sem rede, sem credenciais reais e sem `pyspark`.
2. `.venv/Scripts/python -m pytest -m rede` continua passando.
3. `scripts/testar-spark-local.sh`, com o daemon ligado, termina com código 0 e imprime `SPARK_VENDAS_OK`, além das contagens e do resultado da paridade.
4. `.venv/Scripts/python -m pytest tests/test_vendas_spark.py` cobre, com `mock_aws`: cópia para `dados.parquet` e limpeza do temporário; mais de um `part-*` é falha, e nada é publicado; acima de 1% há quarentena, sem Parquet nem catálogo; sem rejeições, apaga a quarentena anterior; catálogo depois da cópia; falha na cópia não chama o catálogo.
5. Argumento inválido e tabela fora de `TABELAS_SPARK` são testados, sem chamada ao S3.
6. O relatório informa a versão de Python e Spark da imagem, se o `pyarrow` existe nela e quanto tempo e memória o job real usou no container.
7. `git diff --name-only main...HEAD` lista só arquivos do escopo, mais a tarefa, no commit do arquiteto. `git status --short` termina vazio.
