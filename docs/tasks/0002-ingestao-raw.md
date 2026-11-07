# 0002. Ingestão na camada raw

- Papel: data-engineer
- Fase do README: 3

## Objetivo
Ter o código de uma Lambda que copia, para a raw, as tabelas escolhidas do AdventureWorks e as cotações PTAX do Banco Central, sem alterar os bytes da origem, com testes que não chamam a AWS real. Veja o ADR 0001.

## Escopo
- `src/datalake/__init__.py`, `src/datalake/fontes.py` e `src/datalake/ingestao.py`
- `tests/test_fontes.py`, `tests/test_ingestao.py`, `tests/test_ingestao_rede.py` e `tests/fixtures/`
- `pytest.ini`: acrescentar `pythonpath = src`, o marcador `rede` e `addopts = -m "not rede"`
- `.gitignore`, só se precisar ignorar um novo artefato local
- Esta tarefa e o ADR 0001 são do arquiteto: não os altere

## Fora do escopo
- Terraform, Step Functions, Scheduler e empacotamento da Lambda.
- Parquet, silver e catálogo.
- Dependências de runtime: use só a biblioteca padrão e o `boto3` que a Lambda já traz. Se precisar de outra, relate.

## Contratos

### Tabelas do AdventureWorks
Em `datalake/fontes.py`, um mapeamento imutável de tabela para domínio, com exatamente estas 23 tabelas:

| Domínio | Tabelas |
|---|---|
| `vendas` | `SalesOrderHeader`, `SalesOrderDetail`, `Customer`, `SalesTerritory`, `SpecialOffer`, `SalesPerson` |
| `compras` | `PurchaseOrderHeader`, `PurchaseOrderDetail`, `Vendor`, `ShipMethod` |
| `producao` | `Product`, `ProductSubcategory`, `ProductCategory`, `WorkOrder`, `ScrapReason` |
| `rh` | `Employee`, `Department`, `EmployeeDepartmentHistory`, `EmployeePayHistory`, `Shift` |
| `financas` | `Currency`, `CurrencyRate`, `SalesTaxRate` |

### Origens
- AdventureWorks: `https://raw.githubusercontent.com/microsoft/sql-server-samples/1346b94fab23bfa7edfdb32afae52282ddc3bfaa/samples/databases/adventure-works/oltp-install-script/<Tabela>.csv`. O commit fica em uma constante e nunca vira `master`.
- PTAX: `https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/CotacaoMoedaPeriodo(moeda=@moeda,dataInicial=@dataInicial,dataFinalCotacao=@dataFinalCotacao)?@moeda='USD'&@dataInicial='MM-DD-AAAA'&@dataFinalCotacao='MM-DD-AAAA'&$format=json`. As datas vão no formato `MM-DD-AAAA`.
- Moedas aceitas: `USD` e `EUR`.

### Interface da Lambda
- Handler: `datalake.ingestao.handler`. Variável de ambiente obrigatória: `BUCKET_RAW`.
- `load_date` é obrigatório no evento, no formato `AAAA-MM-DD`. O código não usa o relógio para decidir o destino, assim uma nova tentativa grava no mesmo lugar.

Eventos:
```json
{"fonte": "adventureworks", "tabela": "Currency", "load_date": "2026-11-07"}
{"fonte": "bcb_ptax", "moeda": "USD", "load_date": "2026-11-07"}
{"fonte": "bcb_ptax", "moeda": "USD", "load_date": "2026-11-07", "data_inicial": "2026-01-01", "data_final": "2026-03-31"}
```
No PTAX, sem as datas, a janela vai de `load_date` menos 30 dias até `load_date`. As duas datas vêm juntas ou nenhuma vem, e `data_inicial` não pode ser maior que `data_final`. Campo desconhecido no evento é inválido, para que um erro de digitação nas datas não caia em silêncio na janela padrão.

Retorno:
```json
{"fonte": "adventureworks", "chave_origem": "Currency", "load_date": "2026-11-07", "bucket": "...", "key": "...", "bytes": 1234, "sha256": "..."}
```
`chave_origem` é a tabela ou a moeda.

### Caminhos na raw
- `adventureworks/<dominio>/<tabela_em_snake_case>/load_date=AAAA-MM-DD/<Tabela>.csv`, por exemplo `adventureworks/vendas/sales_order_header/load_date=2026-11-07/SalesOrderHeader.csv`
- `bcb/ptax/moeda=USD/load_date=AAAA-MM-DD/cotacoes_<data_inicial>_<data_final>.json`, com as datas em `AAAA-MM-DD`. A janela entra no nome para que um backfill no mesmo dia não apague a carga padrão.

Cada objeto recebe os metadados S3 `origem-url` e `sha256`. O corpo é o da resposta, sem nenhuma alteração.

### Erros
A Step Functions vai decidir as novas tentativas pelo nome destas exceções, então os nomes fazem parte do contrato:
- `ErroTransitorio`: timeout, falha de rede, HTTP 429 e HTTP 5xx.
- `ErroPermanente`: outro HTTP 4xx, evento inválido, corpo vazio, ou resposta do PTAX que não seja JSON com a lista `value`. Lista vazia é válida, porque a janela pode não ter dias úteis.

Nenhum objeto é gravado quando há erro. O timeout de cada requisição é de 30 segundos. O código não repete requisições: quem repete é a Step Functions. As exceções de escrita no S3 não são engolidas nem convertidas.

### Testes
- Os testes padrão não usam rede: o HTTP é substituído por dublê e o S3 pelo `mock_aws`. Há uma amostra real pequena em `tests/fixtures/`.
- `tests/test_ingestao_rede.py`, com o marcador `rede`, baixa de verdade as 23 tabelas e o PTAX de `USD`, gravando no `mock_aws`. Confere, para cada tabela: UTF-8 válido, sem BOM, e o mesmo número de colunas em todas as linhas não vazias. Nesse número de colunas, um campo pode conter quebras de linha só se você comprovar que isso acontece na origem; nesse caso, relate.

## Critérios de aceitação
Rode com o `.venv` do projeto.

1. `.venv/Scripts/python -m pytest` passa sem acesso à rede e sem credenciais reais.
2. `.venv/Scripts/python -m pytest -m rede` passa, com as 23 tabelas e o PTAX.
3. Há teste de que a mesma carga executada duas vezes deixa um único objeto, com os mesmos bytes.
4. Há teste de que HTTP 503 levanta `ErroTransitorio`, HTTP 404 levanta `ErroPermanente`, e que nenhum dos dois grava objeto.
5. Há teste de evento inválido: fonte, tabela ou moeda desconhecidas, `load_date` ausente ou malformado, só uma das datas da janela, janela invertida e campo desconhecido.
6. Há teste de que tabela inexistente no mapeamento não dispara nenhuma requisição, e de que nenhum valor do evento é colocado na URL sem validação.
7. Há teste de que os corpos gravados são idênticos aos recebidos, byte a byte, e de que `sha256` confere.
8. `git grep -n "master" src/` não encontra nada.
9. `git diff --name-only main...HEAD` lista só arquivos do escopo, mais a tarefa e o ADR.
10. `git status --short` termina vazio.
11. Há teste de que duas janelas diferentes do PTAX no mesmo `load_date` deixam dois objetos, e a carga padrão não é alterada pelo backfill.
