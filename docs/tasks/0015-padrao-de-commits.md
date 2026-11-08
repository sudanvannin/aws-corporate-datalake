# 0015. Verificação do padrão de commits

- Papel: platform-engineer
- Fase do README: 2

## Objetivo
Garantir a regra de mensagens de commit do `AGENTS.md` com um script, um job no CI e um hook local opcional, sem cobrar os commits anteriores à regra.

## Escopo
- `scripts/verificar-commits.sh`
- `.githooks/commit-msg`
- `.github/workflows/ci.yml`: um job novo
- `tests/test_verificar_commits.py` e `tests/test_workflows.py`
- `README.md`: uma seção curta sobre o padrão e o hook
- Esta tarefa é do arquiteto: não a altere

## Fora do escopo
- Reescrever o histórico.
- Ativar o hook na máquina do usuário: `git config core.hooksPath` é decisão dele, e o README explica como.
- Ferramentas de terceiros, como `commitlint`, que exigiriam Node.

## Contratos

### Regra
A do `AGENTS.md`, seção "Mensagens de commit". A expressão regular da primeira linha fica em um só lugar, no script, e o hook a reaproveita:
- tipo da lista;
- escopo obrigatório da lista, entre parênteses;
- `!` opcional;
- `: ` e uma descrição que não começa com maiúscula e não termina com ponto;
- no máximo 72 caracteres.

Também passam:
- as mensagens que o próprio Git gera em `git revert` e `fixup!`/`squash!`, para não travar o fluxo;
- um merge com `Merge ` no começo.

### Corte
O commit `ee217b4` (`docs(tarefa): define Conventional Commits para os agentes`) é o primeiro que segue a regra. O script nunca cobra um commit que seja ancestral dele, mesmo se o intervalo pedido o incluir. O hash fica em uma constante, com um comentário.

### `scripts/verificar-commits.sh`
- `set -euo pipefail`, executável de qualquer diretório do repositório.
- Uso:
  - `scripts/verificar-commits.sh <base>..<head>` confere os commits do intervalo.
  - `scripts/verificar-commits.sh --mensagem <arquivo>` confere uma mensagem, para o hook.
- Lista cada commit inválido com hash curto e primeira linha, e termina com código 1. Se todos forem válidos, imprime `COMMITS_OK n=<quantidade>` e termina com código 0. Intervalo vazio também é código 0.
- Comentários do Git (`#`) e linhas em branco no início da mensagem são ignorados no modo `--mensagem`.

### Hook
`.githooks/commit-msg` chama o script em modo `--mensagem`, com LF e modo `100755`.

### CI
Job `commits`, no `ci.yml` existente:
- `permissions: contents: read`, `fetch-depth: 0` no checkout, sem segredo e sem acesso à AWS.
- Em `pull_request`, confere `origin/<base>..HEAD`.
- Em `push`, confere `<before>..<after>`. Quando `before` for só zeros, como em branch novo, confere `ee217b4..<after>`.
- Actions fixadas por SHA, como as outras.

### README
Uma seção "Commits", com a regra resumida, o link para o `AGENTS.md`, o script e como ativar o hook com `git config core.hooksPath .githooks`.

## Critérios de aceitação
1. `.venv/Scripts/python -m pytest` passa. `tests/test_verificar_commits.py` cria repositórios Git temporários com `tempfile` e cobre:
   - mensagens válidas e inválidas: sem escopo, escopo fora da lista, tipo fora da lista, maiúscula, ponto final, primeira linha com 73 caracteres e `!` com rodapé;
   - `Merge`, `Revert` e `fixup!`;
   - o corte, em que um ancestral inválido nunca é cobrado;
   - o intervalo vazio;
   - o modo `--mensagem`, com comentários do Git.
2. `tests/test_workflows.py` confere o job novo: `contents: read`, `fetch-depth: 0`, actions por SHA e nenhum `secrets.`.
3. `scripts/verificar-commits.sh ee217b4..HEAD` no próprio branch termina com `COMMITS_OK`.
4. `bash -n` passa nos dois scripts, e `git ls-files --eol -s` mostra LF e `100755`.
5. `git diff --name-only main...HEAD` lista só arquivos do escopo, mais a tarefa e o `AGENTS.md`, nos commits do arquiteto. `git status --short` termina vazio.
6. Todos os commits do branch seguem a regra, inclusive os seus.
