# 0000. Quebras de linha em LF

- Papel: platform-engineer
- Fase do README: 1

## Objetivo
Fixar as quebras de linha do repositório em LF, para que `scripts/review.sh` rode no bash mesmo com `core.autocrlf=true` no Windows.

## Escopo
`.gitattributes` e esta tarefa.

## Fora do escopo
Qualquer outro arquivo.

## Contratos
Nenhum.

## Critérios de aceitação
- `git ls-files --eol scripts/review.sh` mostra `i/lf` e `attr/text=auto eol=lf`.
- Nenhum outro arquivo foi alterado além de `.gitattributes` e `docs/tasks/0000-line-endings.md`.
