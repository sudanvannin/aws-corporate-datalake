#!/usr/bin/env bash
# Roda a revisão do Codex sobre o branch atual.
# Uso: scripts/review.sh <data|platform> <docs/tasks/NNNN-slug.md> [branch-base]
set -euo pipefail

if [ "$#" -lt 2 ]; then
  echo "Uso: scripts/review.sh <data|platform> <docs/tasks/NNNN-slug.md> [branch-base]" >&2
  exit 2
fi

reviewer="$1"
task="$2"
base="${3:-main}"
model="${REVIEW_MODEL:-gpt-6.1-sol}"

root="$(git rev-parse --show-toplevel)"
role="$root/reviewers/$reviewer-reviewer.md"

if [ ! -f "$role" ]; then
  echo "Revisor desconhecido: $reviewer. Use data ou platform." >&2
  exit 2
fi

if [ ! -f "$root/$task" ]; then
  echo "Tarefa não encontrada: $task" >&2
  exit 2
fi

branch="$(git rev-parse --abbrev-ref HEAD)"
if [ "$branch" = "$base" ]; then
  echo "Você está em $base. Troque para o branch da tarefa antes de revisar." >&2
  exit 2
fi

mkdir -p "$root/.reviews"
out="$root/.reviews/${branch//\//_}-$reviewer-$(date +%Y%m%d-%H%M%S).md"

# `codex exec review --base` não aceita instruções próprias, então o diff vai no prompt.
# O sandbox só leitura impede o revisor de editar arquivos ou rodar apply.
{
  cat "$role"
  printf '\n\n# Tarefa revisada\n\n'
  cat "$root/$task"
  printf '\n\n# Alterações do branch %s em relação a %s\n\n' "$branch" "$base"
  printf 'Use `git diff %s...HEAD` e leia os arquivos inteiros quando precisar de contexto.\n\n' "$base"
  printf '```text\n'
  git -C "$root" diff --stat "$base...HEAD"
  printf '```\n'
} | codex exec \
  -C "$root" \
  -m "$model" \
  -c 'model_reasoning_effort="high"' \
  -s read-only \
  --ephemeral \
  -o "$out" \
  -

echo "Revisão salva em $out"
