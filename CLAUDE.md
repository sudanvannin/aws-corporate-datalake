@AGENTS.md

## Delegação no Claude Code

- A sessão principal faz o papel de arquiteto, definido em `.claude/agents/data-lake-architect.md`.
- O trabalho de implementação vai para os subagentes `data-engineer` e `platform-engineer`, que rodam no Opus com esforço médio.
- As revisões vão para o Codex com `scripts/review.sh`, nunca para um subagente Claude.
