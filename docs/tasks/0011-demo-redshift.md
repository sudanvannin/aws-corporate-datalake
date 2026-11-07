# 0011. SQL da demonstração no Redshift

- Papel: data-engineer
- Fase do README: 5

## Objetivo
Ter o SQL da demonstração e o executor pela Data API, para levar a gold ao Redshift e consultá-la, com reconciliação ao fim, testados sem nenhuma chamada à AWS. Veja o ADR 0002.

## Escopo
- `scripts/redshift/carga.sql` e `scripts/redshift/consultas.sql`
- `scripts/rodar-demo-redshift.sh`
- `scripts/testar-redshift-local.sh` e `scripts/testar_redshift_local.py`
- `tests/test_rodar_demo_redshift.py`
- `README.md`: seção "Demonstração com Redshift" e tabela de status
- Esta tarefa é do arquiteto: não a altere

## Fora do escopo
- Terraform e IAM.
- Alterar `dbt/`, `src/` ou `.github/`.
- Rodar o executor contra a AWS.

## Contratos

### `carga.sql`
Cada comando termina com `;`, sem `;` dentro de textos ou comentários, e o arquivo pode ser reexecutado:
1. `create external schema if not exists gold_externo from data catalog database 'corp_datalake_gold' iam_role default`.
2. `create schema if not exists demo`.
3. `drop table if exists` seguido de CTAS das tabelas locais, a partir de `gold_externo`:
   - `demo.fct_vendas`, com `distkey(product_id)` e `sortkey(data_pedido)`.
   - `demo.dim_produto`, `demo.dim_territorio` e `demo.dim_data`, com `diststyle all`.

Selecione as colunas pelo nome, nunca com `*`, e só as usadas em `consultas.sql`, mais as chaves.

### `consultas.sql`
Consultas de leitura sobre `demo`, sem nada específico do Redshift, para também rodarem em DuckDB:
1. Receita em BRL por mês.
2. Receita em BRL por categoria.
3. Receita em BRL por território.
4. As 10 maiores receitas por produto.
5. Reconciliação: `count(*)` e `sum(line_total_brl)` de `demo.fct_vendas`.

### Executor
`scripts/rodar-demo-redshift.sh`, para o usuário rodar. `set -euo pipefail`, executável de qualquer diretório, com `us-east-1`.
- Recebe workgroup e ARN do segredo por `REDSHIFT_WORKGROUP` e `REDSHIFT_SECRET_ARN`. Sem eles, código 2 e mensagem dizendo como obtê-los com `terraform output`. O valor do segredo nunca é lido nem impresso: só o ARN é usado.
- Banco `demo`. Executa um comando por vez, com `aws redshift-data execute-statement`, espera com `describe-statement`, com um limite de 10 minutos, e imprime os resultados das consultas com `get-statement-result`.
- Em caso de `FAILED`, `ABORTED` ou tempo excedido, termina com código 1 e diz qual comando falhou, sem seguir para o próximo.
- Depois das consultas, confere a reconciliação contra `gold_externo.fct_vendas`, comparando `count(*)` e `sum(line_total_brl)`. Divergência é código 1. Com igualdade, imprime `REDSHIFT_DEMO_OK`.
- Termina lembrando de desligar o Redshift no mesmo dia, com o comando exato.
- Só usa `aws redshift-data`: nenhum outro serviço é chamado.

### Teste local
`scripts/testar-redshift-local.sh`, com `.venv-dbt`, exige `data/dbt-local.duckdb`, e sem ele diz o que rodar. Chama `scripts/testar_redshift_local.py`, que:
- Valida `carga.sql` e `consultas.sql` com `sqlglot`, no dialeto `redshift`, comando a comando.
- Confere que nenhum nome de coluna da carga está fora de `dbt/models/gold`, pelo schema real do DuckDB.
- Em DuckDB, em memória, liga o arquivo local em somente leitura, cria `demo` com as tabelas equivalentes à carga, usando as colunas selecionadas em `carga.sql`, sem as cláusulas do Redshift, e roda `consultas.sql`.
- Confere que a reconciliação dá 121.317 linhas e R$ 588.918.697,22, e que as somas das consultas 1 a 3 dão o mesmo total.
- Imprime `REDSHIFT_LOCAL_OK`.

### README
- A seção "Demonstração com Redshift" explica o executor e estima o custo de uma execução completa: pelo menos 60 segundos por uso, a US$ 1,44 por hora em 4 RPU, sem prometer um valor exato.
- A tabela de status: a fase 5 passa a "Terraform e scripts escritos, ainda não aplicados".

## Critérios de aceitação
1. `scripts/testar-redshift-local.sh` termina com código 0 e imprime `REDSHIFT_LOCAL_OK`, com os totais.
2. `.venv/Scripts/python -m pytest` passa. `tests/test_rodar_demo_redshift.py` roda o executor em `bash`, com um `aws` falso no `PATH`, sem rede, com a mesma guarda de `tests/test_verificar_remocao.py`, e cobre: variáveis ausentes, código 2 e nenhuma chamada; sucesso imprime `REDSHIFT_DEMO_OK`; `FAILED` para no comando certo, código 1; tempo excedido, com limite reduzido por variável de ambiente, código 1; divergência na reconciliação, código 1; todas as chamadas são de `redshift-data` e nenhuma lê o valor do segredo.
3. `bash -n` passa nos scripts, e `git ls-files --eol -s` mostra LF e `100755`.
4. `git grep -nE "AKIA|aws_secret|secretsmanager" scripts/redshift scripts/rodar-demo-redshift.sh` não encontra nada.
5. `git diff --name-only main...HEAD` lista só arquivos do escopo, mais a tarefa, no commit do arquiteto. `git status --short` termina vazio.
6. O relatório lista o que só a primeira execução real verifica.
