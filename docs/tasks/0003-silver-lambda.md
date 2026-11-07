# 0003. Silver em Parquet e catálogo, pela Lambda

- Papel: data-engineer
- Fase do README: 3

## Objetivo
Ter os contratos das 23 tabelas e o código de uma Lambda que transforma a raw em Parquet tipado e sem duplicatas, manda as linhas inválidas para a quarentena e registra a tabela no Glue Data Catalog, para as 21 tabelas pequenas e o PTAX. Veja o ADR 0001.

## Escopo
- `src/datalake/contratos.py` e `src/datalake/transformacao.py`
- `tests/test_contratos.py`, `tests/test_transformacao.py`, `tests/test_contratos_rede.py` e `tests/fixtures/`
- `requirements-dev.txt`: acrescentar `pyarrow==25.0.1` e trocar `moto[s3]` por `moto[s3,glue]`, com a mesma versão
- Esta tarefa e o ADR 0001 são do arquiteto: não os altere

## Fora do escopo
- `SalesOrderHeader` e `SalesOrderDetail` na silver: eles terão contrato aqui, mas o job Spark é de outra tarefa.
- Terraform, Step Functions, empacotamento e banco do Glue.
- Gold e dbt.
- `pandas` e `awswrangler`: use só `pyarrow`, biblioteca padrão e `boto3`. O `pyarrow` virá da layer `AWSSDKPandas-Python312`.

## Contratos

### Contrato das tabelas
`datalake/contratos.py` descreve as 23 tabelas, com as colunas na ordem do arquivo. A fonte é o `instawdb.sql` do commit fixado no ADR 0001. Para cada coluna: nome na silver, tipo, nulabilidade e se entra na silver. Para cada tabela: a chave natural, igual à chave primária no `instawdb.sql`.

Os nomes ficam em snake_case, com siglas juntas: `SalesOrderID` vira `sales_order_id`, `NationalIDNumber` vira `national_id_number` e `SalesYTD` vira `sales_ytd`. `SalesTerritory.Group` vira `territory_group`, porque `group` é palavra reservada. Nenhuma coluna da silver pode ter nome reservado do Athena.

Tipos:

| SQL Server | Silver | Texto aceito |
|---|---|---|
| `int`, `smallint`, `tinyint` | `int` | inteiro |
| `bit` e tipos de usuário baseados nele, como `Flag` e `NameStyle` | `boolean` | `0` ou `1` |
| `money` | `decimal(19,4)` | decimal, como `.0000` |
| `smallmoney` | `decimal(10,4)` | decimal |
| `decimal(p,s)` e `numeric(p,s)` | `decimal(p,s)` | decimal |
| `numeric(38,6)` calculado (`LineTotal`) | `decimal(38,6)` | decimal |
| `datetime` | `timestamp` | `AAAA-MM-DD HH:MM:SS[.fff]` |
| `date` | `date` | `AAAA-MM-DD` |
| `time` | `string` | texto |
| textos, `uniqueidentifier`, `hierarchyid` e tipos de usuário de texto | `string` | texto |

Colunas calculadas presentes no arquivo fazem parte do contrato e são anuláveis conforme o resultado real. Colunas que não entram na silver:
- `rowguid`, em todas as tabelas.
- `Employee`: `NationalIDNumber`, `LoginID`, `BirthDate` e `MaritalStatus`.
- `SalesOrderHeader`: `CreditCardID` e `CreditCardApprovalCode`.

### Regras de linha
- O separador é tab, o fim de linha é LF e não há cabeçalho nem aspas. Uma linha vazia no fim do arquivo é ignorada.
- Texto: remova os espaços à direita, porque `nchar` vem preenchido. Depois disso, vazio é nulo em qualquer tipo.
- Linha rejeitada: número de colunas diferente do contrato, valor que não converte, escala maior que a do tipo (nunca arredondar), ou nulo em coluna não anulável.
- Duplicata: mesma chave natural de uma linha válida anterior. A primeira fica. As demais vão para a quarentena com o motivo `duplicata`.
- Toda linha lida termina em exatamente um destino: `lidas = gravadas + rejeitadas`, em que `rejeitadas` inclui as duplicatas.
- A silver acrescenta `load_date` (`date`, não nula), a data da carga de origem.

### PTAX
A tabela `ptax_cotacao` junta todos os objetos de `bcb/ptax/`, em todas as moedas e datas de carga. Ela é recriada por inteiro a cada execução.

| Coluna | Tipo | Nula | Origem |
|---|---|---|---|
| `moeda` | `string` | não | `moeda=` do caminho |
| `data_hora_cotacao` | `timestamp` | não | `dataHoraCotacao`, horário de Brasília, sem conversão de fuso |
| `data_cotacao` | `date` | não | a data de `dataHoraCotacao` |
| `tipo_boletim` | `string` | não | `tipoBoletim` |
| `cotacao_compra` | `decimal(13,5)` | não | `cotacaoCompra` |
| `cotacao_venda` | `decimal(13,5)` | não | `cotacaoVenda` |
| `paridade_compra` | `decimal(13,5)` | não | `paridadeCompra` |
| `paridade_venda` | `decimal(13,5)` | não | `paridadeVenda` |
| `load_date` | `date` | não | `load_date=` do caminho |

- Os números do JSON são lidos como `Decimal`, nunca como `float`.
- A chave é `moeda`, `data_hora_cotacao` e `tipo_boletim`, comparando o texto original da data e hora. Quando a mesma chave aparece em objetos diferentes, fica o registro do maior `load_date` e, no empate, o da maior chave no S3. Isso não é rejeição: as janelas se sobrepõem de propósito, e o retorno conta esses casos em `sobrepostas`.
- A ordem da gravação é por `moeda`, `data_hora_cotacao` e `tipo_boletim`.

### Interface da Lambda
- Handler: `datalake.transformacao.handler`.
- Variáveis de ambiente obrigatórias: `BUCKET_RAW`, `BUCKET_SILVER` e `GLUE_DATABASE_SILVER`.

Eventos, com campo desconhecido inválido, como na ingestão:
```json
{"fonte": "adventureworks", "tabela": "Currency", "load_date": "2026-11-07"}
{"fonte": "bcb_ptax"}
```
`SalesOrderHeader` e `SalesOrderDetail` são inválidos neste handler.

Retorno:
```json
{"tabela_glue": "financas_currency", "bucket": "...", "key": "...", "lidas": 105, "gravadas": 105, "rejeitadas": 0, "sobrepostas": 0}
```

### Caminhos na silver
- `adventureworks/<dominio>/<tabela_em_snake_case>/dados.parquet`
- `bcb/ptax_cotacao/dados.parquet`
- `_quarentena/adventureworks/<tabela_em_snake_case>/load_date=AAAA-MM-DD/rejeitadas.jsonl`
- `_quarentena/bcb/ptax_cotacao/rejeitadas.jsonl`

Cada linha da quarentena é um JSON com `linha` (número, a partir de 1, ou a chave de origem no PTAX), `motivo` e `conteudo`. No AdventureWorks, `conteudo` é o texto original. No PTAX, é o registro reserializado, com os números como vieram, e a referência byte a byte é o objeto na raw, indicado em `linha`.

### Quarentena e limite
- Sem rejeições, um arquivo de quarentena anterior no mesmo caminho é apagado, para a reexecução não deixar resíduo.
- Com rejeições, a quarentena é gravada antes do Parquet.
- Se `rejeitadas / lidas` passar de 1%, ou se nenhuma linha for lida, a Lambda levanta `ErroPermanente` depois da quarentena, sem gravar o Parquet e sem tocar no catálogo. A silver anterior continua valendo.

### Parquet e catálogo
- Um objeto Parquet por tabela, com compressão Snappy, `timestamp` em milissegundos e decimais como `decimal128`. O arquivo é montado em memória e enviado com um único `PutObject`.
- Tabela no Glue: banco `GLUE_DATABASE_SILVER`, nome `<dominio>_<tabela_em_snake_case>` ou `bcb_ptax_cotacao`, `EXTERNAL_TABLE`, `classification=parquet`, com a pasta do objeto como `Location` e os formatos e o SerDe de Parquet, para o Athena ler sem crawler. Sem partições.
- Sempre depois do Parquet: cria a tabela, ou a atualiza se já existir. Os tipos no Glue são os mesmos do contrato.
- O banco já existe: se não existir, o erro não é tratado.

### Erros
Reutilize `ErroTransitorio` e `ErroPermanente`, de um só lugar, sem duplicar as classes. Evento inválido, objeto de origem ausente e limite de rejeição são `ErroPermanente`. Erros do S3 e do Glue, fora os casos acima, passam sem conversão.

## Critérios de aceitação
Rode com o `.venv` do projeto, depois de instalar `requirements-dev.txt`.

1. `.venv/Scripts/python -m pytest` passa sem rede e sem credenciais reais.
2. `.venv/Scripts/python -m pytest -m rede` passa: para as 23 tabelas, com os arquivos reais do commit fixado, zero rejeições, nenhuma duplicata e `lidas` igual ao número de linhas do arquivo. Se os dados reais violarem o contrato, relate a tabela, a linha e o motivo em vez de afrouxar a regra.
3. Teste com o `pyarrow` lê de volta o Parquet e confere, para `Currency`, `Employee` e o PTAX: nomes, tipos, valores e `load_date`. `Employee` não pode ter as colunas excluídas, e nenhuma tabela pode ter `rowguid`.
4. Teste por regra de rejeição: colunas a mais e a menos, inteiro inválido, decimal com escala maior, data inválida, booleano fora de `0` e `1`, nulo proibido e duplicata. Cada caso confere motivo, contagem e `lidas = gravadas + rejeitadas`.
5. Teste de limite: acima de 1%, há quarentena, nenhum Parquet novo, catálogo intacto e silver anterior preservada. Exatamente 1% passa.
6. Teste de reexecução: mesma entrada duas vezes dá as mesmas linhas, um único Parquet e uma única tabela no Glue. Uma reexecução sem rejeições apaga a quarentena anterior.
7. Teste do PTAX: janelas sobrepostas não duplicam, e fica o valor do maior `load_date`. Moedas diferentes não se misturam. Valores como `5.18570` chegam sem erro de ponto flutuante.
8. Teste de catálogo com `mock_aws`: a tabela é criada, é atualizada na segunda execução e tem `Location`, tipos, SerDe e parâmetros esperados.
9. Teste de evento inválido, incluindo `SalesOrderHeader`, `SalesOrderDetail` e campo desconhecido, sem nenhuma chamada ao S3.
10. Teste de ordem: se o catálogo falhar, o erro aparece e o Parquet já gravado é o da entrada atual; se o `PutObject` do Parquet falhar, o catálogo não é chamado.
11. `git diff --name-only main...HEAD` lista só arquivos do escopo, mais a tarefa e o ADR 0001, nos commits do arquiteto.
12. `git status --short` termina vazio.
