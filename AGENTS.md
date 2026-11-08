# Regras para agentes

Este arquivo vale para todos os agentes do projeto, Claude e Codex. Leia também o `README.md`, que descreve a arquitetura e as fases.

## Papéis

| Papel | Quem executa | Faz | Não faz |
|---|---|---|---|
| Arquiteto | Claude (sessão principal) | Escreve as tarefas e os ADRs, delega, aceita ou recusa entregas e faz o merge | Código de produção |
| `data-engineer` | Claude, subagente Opus com esforço médio | Python, Lambda, Glue Spark, dbt e testes | Terraform |
| `platform-engineer` | Claude, subagente Opus com esforço médio | Terraform, IAM, CI/CD e o ambiente local | Lógica de pipeline |
| `data-reviewer` | Codex, `gpt-6.1-sol` | Revisa entregas do `data-engineer` | Editar arquivos |
| `platform-reviewer` | Codex, `gpt-6.1-sol` | Revisa entregas do `platform-engineer` | Editar arquivos |

Quem implementa não revisa o próprio trabalho. Os papéis de revisão estão em `reviewers/`.

## Fluxo de uma tarefa

1. O arquiteto escreve `docs/tasks/NNNN-slug.md` com o modelo abaixo e cria o branch `task/NNNN-slug` a partir de `main`.
2. O implementador trabalha só nesse branch, faz commits pequenos e termina com as quality gates passando.
3. O revisor roda `scripts/review.sh <data|platform> docs/tasks/NNNN-slug.md`. O resultado fica em `.reviews/`.
4. Se houver achado bloqueante, o implementador corrige e a revisão roda de novo. Depois de duas rodadas sem acordo, o arquiteto decide.
5. O arquiteto confere os critérios de aceitação e faz o merge em `main`.

## Mensagens de commit

Use Conventional Commits, com a descrição em português, no imperativo e sem ponto final:

```text
tipo(escopo): descrição curta
```

- **Tipos:** `feat`, `fix`, `docs`, `test`, `refactor`, `perf`, `build`, `ci`, `chore` e `revert`.
- **Escopos:** `ingestao`, `silver`, `spark`, `dbt`, `superset`, `redshift`, `infra`, `local`, `ci`, `tarefa` e `adr`. O escopo é obrigatório.
- **Mudança incompatível:** `!` depois do escopo, mais um rodapé `BREAKING CHANGE:` explicando o que quebra.
- **Corpo:** opcional, separado por uma linha em branco. Explica o porquê, não o quê.
- **Primeira linha:** no máximo 72 caracteres.
- **Exemplos:**
  - `feat(ingestao): adiciona a Lambda de ingestão na raw`
  - `fix(superset): impede que o teste herde variáveis de ambiente`
  - `docs(tarefa): adiciona a tarefa 0015`

- **Autoria:** o autor é o dono do repositório. Nenhum commit ou PR leva `Co-Authored-By` nem qualquer menção a um agente ou modelo.

Os commits anteriores a esta regra mantêm a mensagem original, exceto o rodapé de coautoria, que foi removido de todo o histórico.

## Modelo de tarefa

```markdown
# NNNN. Título

- Papel: data-engineer | platform-engineer
- Fase do README: N

## Objetivo
O que deve existir ao final, em uma ou duas frases.

## Escopo
Arquivos e componentes que podem ser criados ou alterados.

## Fora do escopo
O que não deve ser feito nesta tarefa.

## Contratos
Schemas, caminhos no S3, nomes de tabela, variáveis e interfaces.

## Critérios de aceitação
Lista verificável: comando, resultado esperado.
```

## Restrições para todos

- Não rode `terraform apply`, `terraform destroy` nem comando da AWS CLI ou SDK que crie, altere ou apague recursos. Só o usuário faz isso.
- `terraform plan` só com credenciais que o usuário já configurou. Não peça nem grave credenciais.
- Nenhum segredo no código, em teste ou em commit.
- Siga as regras de custo do `README.md`: só `us-east-1`, sem NAT Gateway, sem chave KMS própria, sem crawler agendado e sem serviço com custo fixo.
- Nenhum serviço AWS novo sem ADR aceito em `docs/adr/`. A stack é a do `README.md`.
- Os dados precisam poder ser recriados a partir da origem, porque o ambiente é destruído ao fim de cada sessão.
- Não altere arquivos fora do escopo da tarefa.

## Pronto significa

- Os critérios de aceitação da tarefa foram verificados, com o comando e a saída.
- Testes unitários passam. Testes de integração passam localmente, quando a tarefa os exige.
- `terraform fmt -check` e `terraform validate` passam, quando há Terraform.
- A revisão não tem achado bloqueante aberto.
- O relatório final diz exatamente o que foi executado e o que não foi.
