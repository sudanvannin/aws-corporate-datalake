# 0009. Superset local

- Papel: platform-engineer
- Fase do README: 4

## Objetivo
Ter o Superset rodando localmente no Docker, com um dashboard de vendas provisionado por código, testado contra a gold local em DuckDB, e pronto para consultar o Athena com credenciais temporárias da role `analyst`. Nada do Superset roda na AWS, porque seria um serviço com custo fixo.

## Escopo
- `local/superset/Dockerfile`, `local/superset/docker-compose.yml` e `local/superset/superset_config.py`
- `local/superset/dashboards/`: dashboard e gráficos exportados como YAML
- `local/superset/provisionar.sh`: inicialização no container
- `scripts/testar-superset-local.sh`
- `tests/test_superset_config.py`
- `.gitignore`: o que o teste gerar
- `README.md`: seção "Superset local" e tabela de status
- Esta tarefa é do arquiteto: não a altere

## Fora do escopo
- `dbt/`, `src/` e `infra/terraform/`. Se precisar mudar um deles, relate.
- Superset na AWS, Redis, Celery, Postgres e qualquer serviço além de um container.
- Dashboards de outros domínios.

## Contratos

### Imagem
`local/superset/Dockerfile` parte de `apache/superset:<X.Y.Z>-py312`, a última versão estável publicada há pelo menos duas semanas, fixada por versão exata e digest. A variante `py312` é necessária porque o `duckdb` 2.0.0 exige Python 3.11 ou mais. Instala, com versões fixadas, `PyAthena` e `duckdb-engine`, além de `duckdb==2.0.0`, a mesma versão do dbt. Sem `latest`.

### Compose
- Um único serviço, `superset`, com `ports: 127.0.0.1:8088:8088`, só na interface local.
- Metadados em SQLite, em volume nomeado.
- O compose monta o repositório? Não: só `data/dbt-local.duckdb` em modo somente leitura e `local/superset/dashboards/`.
- Não monta `~/.aws`. Sem valores padrão de senha ou chave: `SUPERSET_SECRET_KEY` e `SUPERSET_ADMIN_PASSWORD` vêm do ambiente, e o compose falha se faltarem (`${VAR:?}`). Nada disso é gravado no repositório.
- As variáveis `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` e `AWS_SESSION_TOKEN` são repassadas só se definidas no shell, sem valor padrão. O teste roda sem elas.
- `SQLLAB_CTAS_NO_LIMIT` e permissões de escrita não são habilitadas: as conexões têm `allow_dml = false`.

### Bancos
- `gold_local`: DuckDB, `duckdb:////data/dbt-local.duckdb?access_mode=READ_ONLY`, ou a forma que a versão aceitar em somente leitura. Sempre provisionado.
- `gold_athena`: `awsathena+rest://@athena.us-east-1.amazonaws.com:443/corp_datalake_gold?s3_staging_dir=<...>&work_group=<...>`, só provisionado se `ATHENA_S3_STAGING_DIR` e `ATHENA_WORK_GROUP` estiverem definidos. Sem credenciais na URL. O README manda usar o workgroup principal (`corp-datalake`), que tem imposição de local de resultados e limite, e as credenciais temporárias da role `analyst`.
- `scripts/testar-superset-local.sh` nunca define essas variáveis, e nenhuma chamada à AWS acontece.

### Dashboard
`Vendas`, sobre `gold_local`, com datasets de `fct_vendas`, `dim_data`, `dim_produto` e `dim_territorio`, e o dataset virtual `vendas_por_dimensao`, porque um gráfico lê um único dataset. Gráficos:
1. Receita em BRL por mês: linha, `sum(line_total_brl)` por `ano_mes`.
2. Receita em BRL por categoria de produto: barras.
3. Receita em BRL por território: barras.
4. Indicador: receita total em BRL.

Os YAMLs ficam no repositório, sem segredo, e são importados pelo `superset import-dashboards` ou equivalente da versão. Com `gold_athena` provisionado, as mesmas definições precisam poder apontar para ele. Se isso exigir uma segunda importação, o README explica como.

### Teste
`scripts/testar-superset-local.sh`, com `set -euo pipefail`, executável de qualquer diretório do repositório, em Git Bash e Linux:
1. Sem o daemon do Docker, ou sem `data/dbt-local.duckdb`, termina com código diferente de zero e diz o que fazer.
2. Gera `SUPERSET_SECRET_KEY` e `SUPERSET_ADMIN_PASSWORD` aleatórias, só em memória, sem gravar em arquivo nem imprimir.
3. Constrói a imagem, sobe o serviço e espera `/health`, com limite de tempo.
4. Pela API REST, autentica, confere que o dashboard `Vendas` e os quatro gráficos existem e pede os dados de cada gráfico.
5. Reconcilia: o indicador e a soma das séries de cada gráfico são iguais, com tolerância de R$ 0,01 por agregação decimal, a `sum(line_total_brl)` de `fct_vendas`, consultada direto no DuckDB local com `.venv-dbt`. Linhas sem categoria entram em `Sem categoria`.
6. Confere que a API recusa uma requisição sem autenticação.
7. Imprime `SUPERSET_LOCAL_OK`, e encerra e remove o container e o volume em qualquer saída, com `trap`.

## Critérios de aceitação
1. Com `scripts/testar-dbt-local.sh` já rodado e o daemon ligado, `scripts/testar-superset-local.sh` termina com código 0 e imprime `SUPERSET_LOCAL_OK`, com os valores reconciliados.
2. Uma segunda execução termina igual, sem resíduos: `docker ps -a` não lista o container e `docker volume ls` não lista o volume do teste.
3. `.venv/Scripts/python -m pytest` passa. `tests/test_superset_config.py` confere que o compose: expõe só `127.0.0.1`; não monta `.aws` nem a raiz do repositório; não tem senha ou chave literal; usa `${...:?}` nos dois segredos; e que o Dockerfile fixa a versão exata, sem `latest`, e os YAMLs não contêm senha ou chave.
4. `git grep -nE "AKIA|aws_secret|SECRET_KEY *= *['\"]" local/superset` não encontra nada.
5. O relatório informa a versão escolhida, o tamanho da imagem e o pico de memória do container. Depois do teste, nada do Superset fica rodando.
6. `git diff --name-only main...HEAD` lista só arquivos do escopo, mais a tarefa, no commit do arquiteto. `git status --short` termina vazio.
7. O relatório lista o que só a primeira conexão real ao Athena verifica.
