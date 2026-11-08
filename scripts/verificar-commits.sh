#!/usr/bin/env bash
# Confere as mensagens de commit contra a seção "Mensagens de commit" do AGENTS.md.
# Uso:
#   scripts/verificar-commits.sh <base>..<head>        confere os commits do intervalo
#   scripts/verificar-commits.sh --mensagem <arquivo>  confere uma mensagem, para o hook commit-msg
#   scripts/verificar-commits.sh --corte               imprime o hash de corte, para o CI
# Código de saída: 0 tudo válido; 1 há mensagem fora do padrão; 2 não foi possível verificar.
set -euo pipefail

# Um erro inesperado também impede a verificação: nunca pode virar COMMITS_OK.
set -o errtrace
trap 'echo "ERRO: falha inesperada na linha $LINENO. Os commits NÃO foram verificados." >&2; exit 2' ERR

# Primeiro commit que segue a regra: "docs(tarefa): define Conventional Commits para os agentes".
# Os anteriores ficam como estão, porque tarefas e revisões citam os hashes: os ancestrais dele
# nunca são cobrados, mesmo se o intervalo pedido os incluir.
CORTE="ccb619a4a92a88ea05f1b7ffd5303132e0c8de99"

# A regra da primeira linha fica só aqui. O hook .githooks/commit-msg chama este script.
TIPOS="feat|fix|docs|test|refactor|perf|build|ci|chore|revert"
ESCOPOS="ingestao|silver|spark|dbt|superset|redshift|infra|local|ci|tarefa|adr"
PRIMEIRA_LINHA="^($TIPOS)\(($ESCOPOS)\)(!?): (.+)$"
MAXIMO=72

uso() {
  echo "Uso: $0 <base>..<head> | --mensagem <arquivo> | --corte" >&2
  exit 2
}

# Deixa em $rodape o último parágrafo da mensagem, se ele vier depois de uma linha em branco.
# O título e o que estiver colado nele nunca são rodapé.
rodape=""
achar_rodape() {
  local linha paragrafo="" paragrafos=0
  rodape=""
  while IFS= read -r linha; do
    if [ -z "${linha//[[:space:]]/}" ]; then
      if [ -n "$paragrafo" ]; then
        paragrafos=$((paragrafos + 1))
        rodape="$paragrafo"
        paragrafo=""
      fi
      continue
    fi
    paragrafo+="$linha"$'\n'
  done <<<"$1"
  if [ -n "$paragrafo" ]; then
    paragrafos=$((paragrafos + 1))
    rodape="$paragrafo"
  fi
  if [ "$paragrafos" -lt 2 ]; then
    rodape=""
  fi
}

# Deixa o motivo da recusa em $motivo e retorna 1 se a mensagem não segue a regra.
motivo=""
validar() {
  local mensagem="$1" linha tamanho descricao incompativel
  linha="${mensagem%%$'\n'*}"
  motivo=""

  # Vale também para as mensagens que o Git gera: o autor é o dono do repositório.
  if grep -Eiq '^[[:space:]]*co-authored-by:' <<<"$mensagem"; then
    motivo="a mensagem tem Co-Authored-By, e o AGENTS.md proíbe coautoria de agente ou modelo"
    return 1
  fi

  # Mensagens que o próprio Git gera, para não travar merge, revert e rebase --autosquash.
  case "$linha" in
    "Merge "* | 'Revert "'* | "fixup! "* | "squash! "*) return 0 ;;
  esac

  # Conta caracteres, não bytes: tira os bytes de continuação do UTF-8.
  tamanho="$(printf '%s' "$linha" | LC_ALL=C tr -d '\200-\277' | wc -c)"
  tamanho=$((tamanho))
  if [ "$tamanho" -gt "$MAXIMO" ]; then
    motivo="a primeira linha tem $tamanho caracteres, e o máximo é $MAXIMO"
    return 1
  fi

  if ! [[ "$linha" =~ $PRIMEIRA_LINHA ]]; then
    motivo="o formato é tipo(escopo): descrição, com tipo em $TIPOS e escopo em $ESCOPOS"
    return 1
  fi
  incompativel="${BASH_REMATCH[3]}"
  descricao="${BASH_REMATCH[4]}"

  # Letras listadas uma a uma: um intervalo A-Z depende do locale, e o acento é comparado como
  # prefixo literal.
  case "$descricao" in
    [[:space:]]*)
      motivo="a descrição começa com espaço"
      return 1
      ;;
    [ABCDEFGHIJKLMNOPQRSTUVWXYZ]* | À* | Á* | Â* | Ã* | Ç* | É* | Ê* | Í* | Ó* | Ô* | Õ* | Ú*)
      motivo="a descrição começa com maiúscula"
      return 1
      ;;
    *.)
      motivo="a descrição termina com ponto"
      return 1
      ;;
  esac

  if [ -n "$incompativel" ]; then
    achar_rodape "$mensagem"
    if ! grep -Eq '^BREAKING CHANGE: [^[:space:]]' <<<"$rodape"; then
      motivo="uma mudança incompatível (!) precisa do rodapé BREAKING CHANGE: no último parágrafo, depois de uma linha em branco"
      return 1
    fi
  fi
  return 0
}

# Modo do hook: ignora comentários do Git, o que vem depois da linha de tesoura do
# commit --verbose e as linhas em branco do início.
conferir_mensagem() {
  local arquivo="$1" linha mensagem="" comecou=""
  if ! [ -f "$arquivo" ]; then
    echo "ERRO: arquivo de mensagem não encontrado: $arquivo" >&2
    exit 2
  fi
  while IFS= read -r linha || [ -n "$linha" ]; do
    linha="${linha%$'\r'}"
    case "$linha" in
      "# ------------------------ >8 ------------------------"*) break ;;
      "#"*) continue ;;
    esac
    if [ -z "$comecou" ] && [ -z "${linha//[[:space:]]/}" ]; then
      continue
    fi
    comecou=1
    mensagem+="$linha"$'\n'
  done <"$arquivo"
  mensagem="${mensagem%$'\n'}"

  if [ -z "$mensagem" ]; then
    echo "Mensagem fora do padrão do AGENTS.md: a mensagem está vazia." >&2
    exit 1
  fi
  if ! validar "$mensagem"; then
    echo "Mensagem fora do padrão do AGENTS.md:" >&2
    echo "  ${mensagem%%$'\n'*}" >&2
    echo "  Motivo: $motivo" >&2
    exit 1
  fi
  echo "COMMITS_OK n=1"
}

conferir_intervalo() {
  local intervalo="$1" base cabeca lista sha mensagem quantidade=0
  base="${intervalo%%..*}"
  cabeca="${intervalo#*..}"
  if [ "$base" = "$intervalo" ] || [ -z "$base" ] || [ -z "$cabeca" ] \
    || [[ "$cabeca" == .* ]] || [[ "$base" == -* ]] || [[ "$cabeca" == -* ]]; then
    uso
  fi

  for ref in "$base" "$cabeca"; do
    if ! git rev-parse --verify -q "$ref^{commit}" >/dev/null; then
      echo "ERRO: commit não encontrado: $ref. Os commits NÃO foram verificados." >&2
      exit 2
    fi
  done
  if ! git rev-parse --verify -q "$CORTE^{commit}" >/dev/null; then
    echo "ERRO: o commit de corte $CORTE não está no repositório. Num clone raso, busque o histórico todo. Os commits NÃO foram verificados." >&2
    exit 2
  fi

  # Exclui os pais do corte e tudo o que vem antes deles. O corte em si segue a regra e é cobrado.
  local exclusoes=() pai pais
  pais="$(git rev-parse "$CORTE^@")"
  while IFS= read -r pai; do
    if [ -n "$pai" ]; then
      exclusoes+=("^$pai")
    fi
  done <<<"$pais"

  lista="$(git rev-list --reverse "$base..$cabeca" "${exclusoes[@]}")"

  local invalidos=()
  while IFS= read -r sha; do
    if [ -z "$sha" ]; then
      continue
    fi
    quantidade=$((quantidade + 1))
    mensagem="$(git log -1 --format=%B "$sha")"
    mensagem="${mensagem//$'\r'/}"
    if ! validar "$mensagem"; then
      invalidos+=("$(git rev-parse --short "$sha") ${mensagem%%$'\n'*}"$'\n'"    Motivo: $motivo")
    fi
  done <<<"$lista"

  if [ "${#invalidos[@]}" -gt 0 ]; then
    echo "Commits fora do padrão do AGENTS.md: ${#invalidos[@]} de $quantidade"
    for invalido in "${invalidos[@]}"; do
      echo "  - $invalido"
    done
    echo "Veja a seção Mensagens de commit do AGENTS.md. Corrija com git commit --amend ou git rebase."
    exit 1
  fi
  echo "COMMITS_OK n=$quantidade"
}

case "${1:-}" in
  --mensagem)
    if [ "$#" -ne 2 ]; then
      uso
    fi
    conferir_mensagem "$2"
    ;;
  --corte)
    if [ "$#" -ne 1 ]; then
      uso
    fi
    echo "$CORTE"
    ;;
  "" | -*)
    uso
    ;;
  *)
    if [ "$#" -ne 1 ]; then
      uso
    fi
    conferir_intervalo "$1"
    ;;
esac
