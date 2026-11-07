# 0001. Ambiente de desenvolvimento local

- Papel: platform-engineer
- Fase do README: 2

## Objetivo
Permitir que o `data-engineer` desenvolva e teste sem nenhuma chamada à AWS real: pytest com moto, Spark no container do Glue e Lambda com `sam local invoke`.

## Escopo
- `local/docker-compose.yml`
- `local/glue/smoke.py`
- `local/sam/template.yaml` e `local/sam/smoke/app.py`
- `requirements-dev.txt`, `requirements-sam.txt` e `pytest.ini`
- `tests/conftest.py` e `tests/test_ambiente_local.py`
- `scripts/smoke-local.sh`
- `.gitignore`: acrescentar `.aws-sam/`, `.venv-sam/` e `.pytest_cache/`
- `README.md`: nova seção "Desenvolvimento local" e a linha da fase 2 na tabela de status
- Esta tarefa

## Fora do escopo
- `infra/terraform/` e qualquer recurso na AWS.
- Lógica de pipeline: ingestão, transformação ou modelos dbt. Os smoke tests não usam dados do projeto.
- CI no GitHub Actions.
- Instalar ferramentas fora dos venvs do projeto, como `make` ou o instalador global do SAM.

## Contratos

### Python
- `requirements-dev.txt`: `pytest`, `moto[s3]` e `boto3`, com versões fixadas por `==`. Instalação em `.venv/`, com Python 3.12.
- `requirements-sam.txt`: `aws-sam-cli`, com versão fixada por `==`. Instalação em `.venv-sam/`, separada porque o SAM restringe as versões de `boto3` e pode conflitar com o moto.

### Pytest
- `tests/conftest.py` tem uma fixture `autouse` que define `AWS_ACCESS_KEY_ID=testing`, `AWS_SECRET_ACCESS_KEY=testing`, `AWS_SESSION_TOKEN=testing` e `AWS_DEFAULT_REGION=us-east-1`, além de remover `AWS_PROFILE`.
- `tests/test_ambiente_local.py` usa `mock_aws` para criar um bucket em `us-east-1`, gravar um objeto e lê-lo de volta.

### Glue
- Imagem `public.ecr.aws/glue/aws-glue-libs:5` (Glue 5.0), no serviço `glue` do compose. Se a tag não existir, relate em vez de trocar de versão por conta própria.
- O compose monta o repositório no container, não monta `~/.aws` e não repassa credenciais do host. Só define `AWS_REGION=us-east-1` e credenciais falsas.
- `local/glue/smoke.py` cria um DataFrame de 3 linhas, grava em Parquet em um diretório temporário do container, lê de volta e imprime exatamente `GLUE_SMOKE_OK linhas=3`. Se a contagem for outra, termina com código diferente de zero.

### SAM
- `local/sam/template.yaml` tem uma única `AWS::Serverless::Function`, com runtime `python3.12`, sem `Events`, sem `Role` e sem nenhum outro recurso.
- O handler `local/sam/smoke/app.py` devolve `{"status": "ok"}`.
- O template existe só para execução local. Não crie `samconfig.toml` nem rode `sam deploy` ou `sam sync`.

### `scripts/smoke-local.sh`
- Bash, com `set -euo pipefail`, executável a partir de qualquer diretório do repositório.
- Roda, nesta ordem: pytest, smoke do Glue e `sam build` seguido de `sam local invoke`, sempre com `--region us-east-1`.
- Usa o `sam` do `PATH` e, se não houver, o de `.venv-sam/`. Funciona no Git Bash do Windows e no Linux.
- Sem o daemon do Docker, termina com código diferente de zero e uma mensagem que diz isso, antes de iniciar os passos que dependem dele.
- No WSL, não usa os executáveis `.exe` de `.venv/Scripts/` nem de `.venv-sam/Scripts/`, porque o WSL não repassa as variáveis exportadas a processos do Windows e o `sam.exe` poderia ler as credenciais reais do host. Sem venv Linux, termina com código diferente de zero e uma mensagem que diz isso, antes de executar o pytest ou o Docker. Um `sam` do `PATH` em `/mnt/` também é ignorado, porque rodaria no Windows. A detecção também precisa funcionar com `wsl -e`.

### README
A seção "Desenvolvimento local" lista os pré-requisitos (Docker, Python 3.12), como criar os dois venvs e como rodar `scripts/smoke-local.sh`. A linha da fase 2 passa para "Ambiente local pronto". A seção também diz que, no WSL, os venvs precisam ser criados no próprio Linux, porque os do Windows são recusados.

## Critérios de aceitação
Sem Docker:

1. `.venv/Scripts/python -m pip install -r requirements-dev.txt` termina com código 0.
2. `.venv/Scripts/python -m pytest` passa, com `tests/test_ambiente_local.py` executado.
3. `.venv-sam/Scripts/python -m pip install -r requirements-sam.txt` termina com código 0.
4. `.venv-sam/Scripts/sam validate --lint --region us-east-1 -t local/sam/template.yaml` passa.
5. `docker compose -f local/docker-compose.yml config` termina com código 0 e a saída não contém `/.aws` nem credencial do host. O texto original pedia `.aws`, o que era impossível porque o nome da imagem contém `public.ecr.aws`. O arquiteto corrigiu o critério depois da entrega.
6. `bash -n scripts/smoke-local.sh` passa.
7. Com o daemon desligado, `scripts/smoke-local.sh` termina com código diferente de zero e diz que o Docker não está disponível. Se o daemon estiver ligado, marque este critério como não executado.
8. `git ls-files --eol scripts/smoke-local.sh` mostra `i/lf`.
9. `git diff --name-only main...HEAD` lista só arquivos do escopo, e nada em `infra/`.
10. `git status --short` não lista `.venv/`, `.venv-sam/`, `.aws-sam/` nem `.pytest_cache/`.

Com o daemon do Docker ligado:

11. `docker compose -f local/docker-compose.yml run --rm glue` com o smoke imprime `GLUE_SMOKE_OK linhas=3`.
12. `sam local invoke` devolve `{"status": "ok"}`.
13. `scripts/smoke-local.sh` termina com código 0.

No WSL, com só os venvs do Windows no repositório:

14. `scripts/smoke-local.sh` termina com código diferente de zero, diz que os venvs do Windows não servem no WSL e não executa nenhum `.exe` dos venvs. O Git Bash continua cumprindo o critério 13.
