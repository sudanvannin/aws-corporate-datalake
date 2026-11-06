# 0000. Quebras de linha em LF

- Papel: platform-engineer
- Fase do README: 1

## Objetivo
Fazer `scripts/review.sh` funcionar no Windows:

- Fixar as quebras de linha do repositório em LF, para que o script rode no bash mesmo com `core.autocrlf=true`.
- Trocar `codex exec review --base` por `codex exec`, porque `--base` não aceita instruções próprias (`error: the argument '--base <BRANCH>' cannot be used with '[PROMPT]'`).

## Escopo
`.gitattributes`, `scripts/review.sh` e esta tarefa. A mudança no script entrou no escopo depois da primeira revisão, por decisão do arquiteto.

## Fora do escopo
Qualquer outro arquivo.

## Contratos
Nenhum.

## Critérios de aceitação
- `git ls-files --eol scripts/review.sh` mostra `i/lf` e `attr/text=auto eol=lf`.
- `bash -n scripts/review.sh` passa.
- O script roda o Codex em sandbox só leitura (`-s read-only`) e grava a revisão em `.reviews/`.
- Nenhum outro arquivo foi alterado além de `.gitattributes`, `scripts/review.sh` e `docs/tasks/0000-line-endings.md`.
