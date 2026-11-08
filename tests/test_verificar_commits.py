"""Roda scripts/verificar-commits.sh em bash, em repositórios Git temporários.

Cada repositório tem usuário falso, hooks e assinatura desligados e nenhuma configuração global ou
de sistema, para o teste não depender do host. O script vai para uma cópia em que o hash de corte
aponta para um commit do repositório temporário.
"""

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).parent.parent
SCRIPT = RAIZ / "scripts" / "verificar-commits.sh"
HOOK = RAIZ / ".githooks" / "commit-msg"
CORTE_REAL = "ccb619a4a92a88ea05f1b7ffd5303132e0c8de99"
LINHA_DO_CORTE = f'CORTE="{CORTE_REAL}"\n'

VALIDA = "feat(ingestao): adiciona a Lambda de ingestão na raw"


def _bash() -> str:
    """No Windows, o bash do PATH do Python costuma ser o do WSL, em system32: fica de fora."""
    if os.name != "nt":
        caminho = shutil.which("bash")
        assert caminho, "bash não encontrado"
        return caminho
    git = shutil.which("git")
    assert git, "git não encontrado: é por ele que se acha o Git Bash"
    for pasta in Path(git).resolve().parents:
        candidato = pasta / "usr" / "bin" / "bash.exe"
        if candidato.is_file():
            return str(candidato)
    pytest.fail(f"Git Bash não encontrado a partir de {git}")


def _ambiente() -> dict[str, str]:
    ambiente = dict(os.environ)
    for nome in list(ambiente):
        if nome.startswith("GIT_"):
            del ambiente[nome]
    ambiente |= {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "LC_ALL": "C.UTF-8",
    }
    return ambiente


@dataclass
class Repo:
    pasta: Path
    script: Path

    def git(self, *argumentos: str, hooks: str = "/dev/null") -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "git",
                "-c",
                f"core.hooksPath={hooks}",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.autocrlf=false",
                *argumentos,
            ],
            cwd=self.pasta,
            env=_ambiente(),
            capture_output=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )

    def _ok(self, *argumentos: str) -> str:
        feito = self.git(*argumentos)
        assert feito.returncode == 0, feito.stderr
        return feito.stdout.strip()

    def commit(self, mensagem: str, conteudo: str | None = None) -> str:
        if conteudo is not None:
            (self.pasta / "dados.txt").write_text(conteudo, encoding="utf-8", newline="\n")
            self._ok("add", "dados.txt")
        arquivo = self.pasta.parent / "mensagem.txt"
        arquivo.write_bytes(mensagem.encode("utf-8"))
        self._ok("commit", "--allow-empty", "-q", "--cleanup=verbatim", "-F", str(arquivo))
        return self._ok("rev-parse", "HEAD")

    def curto(self, sha: str) -> str:
        return self._ok("rev-parse", "--short", sha)

    def usar_corte(self, sha: str) -> None:
        texto = SCRIPT.read_text(encoding="utf-8")
        assert texto.count(LINHA_DO_CORTE) == 1
        self.script.write_bytes(texto.replace(LINHA_DO_CORTE, f'CORTE="{sha}"\n').encode("utf-8"))

    def verificar(self, *argumentos: str, cwd: Path | None = None):
        return subprocess.run(
            [_bash(), self.script.as_posix(), *argumentos],
            cwd=cwd or self.pasta,
            env=_ambiente(),
            capture_output=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )


@pytest.fixture
def repo() -> Iterator[Repo]:
    with tempfile.TemporaryDirectory(prefix="verificar-commits-") as pasta:
        raiz = Path(pasta)
        projeto = raiz / "repo"
        projeto.mkdir()
        (raiz / "bin").mkdir()
        criado = Repo(pasta=projeto, script=raiz / "bin" / "verificar-commits.sh")
        criado._ok("init", "-q")
        criado._ok("config", "user.name", "teste")
        criado._ok("config", "user.email", "teste@example.invalid")
        criado.usar_corte(CORTE_REAL)
        yield criado


def _repo_com_corte(repo: Repo, *mensagens: str) -> tuple[str, list[str]]:
    """Antigo inválido, corte válido e depois as mensagens pedidas. Devolve a raiz e os hashes."""
    raiz = repo.commit("Commit antigo sem padrão.")
    corte = repo.commit("docs(tarefa): define Conventional Commits para os agentes")
    repo.usar_corte(corte)
    return raiz, [repo.commit(mensagem) for mensagem in mensagens]


# Mensagens, uma por commit


VALIDAS = [
    VALIDA,
    # O exemplo do AGENTS.md com fix(superset) tem 73 caracteres e por isso fica de fora.
    "fix(superset): impede que o teste herde variáveis do ambiente",
    "docs(tarefa): adiciona a tarefa 0015",
    "ci(ci): confere o padrão dos commits",
    "test(local): cobre o intervalo vazio\n\nO CI de um branch novo começa vazio.",
    "chore(adr): " + "a" * (72 - len("chore(adr): ")),
    "docs(adr): " + "ç" * (72 - len("docs(adr): ")),
    "feat(redshift)!: troca o schema da carga\n\nBREAKING CHANGE: a carga antiga não roda mais.",
    "refactor(spark): usa `col` em vez de strings",
    "feat(infra)!: troca o schema\n\nCorpo com o porquê.\n\nRefs: 0015\nBREAKING CHANGE: migre antes.",
    "docs(local): cita a regra de autoria\n\nO corpo pode dizer que Co-Authored-By: é proibido.",
]

INVALIDAS = {
    "sem escopo": "feat: adiciona a Lambda",
    "escopo vazio": "feat(): adiciona a Lambda",
    "escopo fora da lista": "feat(lambda): adiciona a Lambda",
    "tipo fora da lista": "feature(ingestao): adiciona a Lambda",
    "tipo com maiúscula": "Feat(ingestao): adiciona a Lambda",
    "maiúscula": "feat(ingestao): Adiciona a Lambda",
    "maiúscula com acento": "feat(ingestao): É a Lambda nova",
    "ponto final": "feat(ingestao): adiciona a Lambda.",
    "73 caracteres": "chore(adr): " + "a" * (73 - len("chore(adr): ")),
    "73 caracteres com acento": "docs(adr): " + "ç" * (73 - len("docs(adr): ")),
    "sem espaço depois dos dois pontos": "feat(ingestao):adiciona a Lambda",
    "descrição vazia": "feat(ingestao): ",
    "! sem rodapé": "feat(redshift)!: troca o schema da carga",
    "! com rodapé vazio": "feat(redshift)!: troca o schema\n\nBREAKING CHANGE: ",
    "BREAKING CHANGE colado no título": "feat(infra)!: troca o schema\nBREAKING CHANGE: migre antes",
    "BREAKING CHANGE fora do último parágrafo": (
        "feat(infra)!: troca o schema\n\nBREAKING CHANGE: migre antes\n\nOutro parágrafo depois."
    ),
    "BREAKING CHANGE indentado": "feat(infra)!: troca o schema\n\n  BREAKING CHANGE: migre antes",
    "Co-Authored-By": f"{VALIDA}\n\nCo-Authored-By: Teste <teste@example.invalid>",
    "co-authored-by minúsculo": f"{VALIDA}\n\nco-authored-by: Teste <teste@example.invalid>",
    "Co-authored-by entre outros rodapés": (
        f"{VALIDA}\n\nCorpo.\n\nRefs: 0015\nCo-authored-by: Modelo <modelo@example.invalid>"
    ),
    "Co-Authored-By em merge": "Merge branch 'lateral'\n\nCo-Authored-By: Teste <teste@example.invalid>",
    "Co-Authored-By em fixup": f"fixup! {VALIDA}\n\nCo-Authored-By: Teste <teste@example.invalid>",
    "mensagem antiga": "Atualiza o roteiro da primeira execução",
}

DO_GIT = [
    "Merge branch 'task/0015-padrao-de-commits'",
    "Merge pull request #15 from usuario/task/0015-padrao-de-commits",
    'Revert "feat(ingestao): adiciona a Lambda"\n\nThis reverts commit abc1234.',
    "fixup! feat(ingestao): adiciona a Lambda",
    "squash! feat(ingestao): adiciona a Lambda",
]


def test_as_linhas_de_teste_tem_o_tamanho_pedido():
    assert len(VALIDAS[5]) == 72
    assert len(VALIDAS[6]) == 72
    assert len(INVALIDAS["73 caracteres"]) == 73
    assert len(INVALIDAS["73 caracteres com acento"]) == 73


@pytest.mark.parametrize("mensagem", VALIDAS + DO_GIT)
def test_mensagem_valida_passa(repo, mensagem):
    raiz, _ = _repo_com_corte(repo, mensagem)

    feito = repo.verificar(f"{raiz}..HEAD")

    assert feito.returncode == 0, feito.stdout + feito.stderr
    assert feito.stdout.strip() == "COMMITS_OK n=2"


@pytest.mark.parametrize("caso", list(INVALIDAS))
def test_mensagem_invalida_falha_com_hash_curto_e_primeira_linha(repo, caso):
    mensagem = INVALIDAS[caso]
    raiz, [invalido] = _repo_com_corte(repo, mensagem)

    feito = repo.verificar(f"{raiz}..HEAD")

    assert feito.returncode == 1, feito.stdout + feito.stderr
    assert "COMMITS_OK" not in feito.stdout
    primeira = mensagem.split("\n")[0]
    assert f"  - {repo.curto(invalido)} {primeira}" in feito.stdout
    assert "Motivo:" in feito.stdout


def test_lista_todos_os_invalidos_e_so_eles(repo):
    raiz, [ruim1, bom, ruim2] = _repo_com_corte(
        repo, "feat: sem escopo", VALIDA, "fix(ci): termina com ponto."
    )

    feito = repo.verificar(f"{raiz}..HEAD")

    assert feito.returncode == 1
    assert "Commits fora do padrão do AGENTS.md: 2 de 4" in feito.stdout
    assert repo.curto(ruim1) in feito.stdout
    assert repo.curto(ruim2) in feito.stdout
    assert repo.curto(bom) not in feito.stdout


def test_merge_de_verdade_passa(repo):
    raiz, _ = _repo_com_corte(repo, VALIDA)
    repo._ok("checkout", "-q", "-b", "lateral")
    repo.commit("docs(local): explica o hook")
    repo._ok("checkout", "-q", "-")
    repo.commit("test(ci): cobre o merge")
    feito_merge = repo.git("merge", "--no-ff", "--no-edit", "-q", "lateral")
    assert feito_merge.returncode == 0, feito_merge.stderr
    assert repo._ok("log", "-1", "--format=%s").startswith("Merge branch 'lateral'")

    feito = repo.verificar(f"{raiz}..HEAD")

    assert feito.returncode == 0, feito.stdout
    assert feito.stdout.strip() == "COMMITS_OK n=5"


def test_revert_gerado_pelo_git_passa(repo):
    raiz, _ = _repo_com_corte(repo)
    alvo = repo.commit(VALIDA, conteudo="algo\n")
    feito_revert = repo.git("revert", "--no-edit", alvo)
    assert feito_revert.returncode == 0, feito_revert.stderr
    assert repo._ok("log", "-1", "--format=%s").startswith('Revert "')

    feito = repo.verificar(f"{raiz}..HEAD")

    assert feito.returncode == 0, feito.stdout
    assert feito.stdout.strip() == "COMMITS_OK n=3"


# Corte


def test_ancestral_invalido_do_corte_nunca_e_cobrado(repo):
    raiz = repo.commit("Primeiro commit.")
    antigo = repo.commit("Commit antigo sem padrão, também inválido.")
    corte = repo.commit("docs(tarefa): define Conventional Commits para os agentes")
    repo.commit(VALIDA)
    repo.usar_corte(corte)

    # O intervalo pedido inclui o antigo, e mesmo assim só o corte e o seguinte são conferidos.
    feito = repo.verificar(f"{raiz}..HEAD")

    assert feito.returncode == 0, feito.stdout
    assert feito.stdout.strip() == "COMMITS_OK n=2"
    assert repo.curto(antigo) not in feito.stdout


def test_intervalo_so_com_ancestrais_do_corte_e_vazio(repo):
    raiz = repo.commit("Primeiro commit.")
    antigo = repo.commit("Commit antigo sem padrão.")
    corte = repo.commit("docs(tarefa): define Conventional Commits para os agentes")
    repo.usar_corte(corte)

    feito = repo.verificar(f"{raiz}..{antigo}")

    assert feito.returncode == 0, feito.stdout
    assert feito.stdout.strip() == "COMMITS_OK n=0"


def test_commit_invalido_depois_do_corte_e_cobrado_e_o_antigo_nao(repo):
    raiz = repo.commit("Primeiro commit.")
    antigo = repo.commit("Commit antigo sem padrão.")
    corte = repo.commit("docs(tarefa): define Conventional Commits para os agentes")
    novo = repo.commit("Commit novo sem padrão")
    repo.usar_corte(corte)

    feito = repo.verificar(f"{raiz}..HEAD")

    assert feito.returncode == 1
    assert repo.curto(novo) in feito.stdout
    assert repo.curto(antigo) not in feito.stdout


def test_branch_que_nao_descende_do_corte_e_cobrado(repo):
    """Só os ancestrais do corte ficam de fora, não tudo o que veio antes no tempo."""
    raiz = repo.commit("Primeiro commit.")
    repo._ok("checkout", "-q", "-b", "lateral")
    lateral = repo.commit("Commit lateral sem padrão")
    repo._ok("checkout", "-q", "-")
    corte = repo.commit("docs(tarefa): define Conventional Commits para os agentes")
    repo.usar_corte(corte)
    feito_merge = repo.git("merge", "--no-ff", "--no-edit", "-q", "lateral")
    assert feito_merge.returncode == 0, feito_merge.stderr

    feito = repo.verificar(f"{raiz}..HEAD")

    assert feito.returncode == 1
    assert repo.curto(lateral) in feito.stdout


def test_corte_ausente_nao_vira_commits_ok(repo):
    raiz = repo.commit("Primeiro commit.")
    repo.commit(VALIDA)
    repo.usar_corte("0" * 40)

    feito = repo.verificar(f"{raiz}..HEAD")

    assert feito.returncode == 2
    assert "COMMITS_OK" not in feito.stdout
    assert "NÃO foram verificados" in feito.stderr


# Intervalo e argumentos


def test_intervalo_vazio(repo):
    _repo_com_corte(repo, VALIDA)

    feito = repo.verificar("HEAD..HEAD")

    assert feito.returncode == 0
    assert feito.stdout.strip() == "COMMITS_OK n=0"


def test_roda_de_um_subdiretorio(repo):
    raiz, _ = _repo_com_corte(repo, VALIDA)
    subpasta = repo.pasta / "a" / "b"
    subpasta.mkdir(parents=True)

    feito = repo.verificar(f"{raiz}..HEAD", cwd=subpasta)

    assert feito.returncode == 0, feito.stderr
    assert feito.stdout.strip() == "COMMITS_OK n=2"


@pytest.mark.parametrize(
    "argumentos",
    [[], ["HEAD"], ["HEAD...HEAD"], ["..HEAD"], ["HEAD.."], ["--outra"], ["a..b", "c..d"]],
)
def test_uso_errado_termina_com_2(repo, argumentos):
    _repo_com_corte(repo, VALIDA)

    feito = repo.verificar(*argumentos)

    assert feito.returncode == 2
    assert "COMMITS_OK" not in feito.stdout


def test_ref_inexistente_termina_com_2(repo):
    _repo_com_corte(repo, VALIDA)

    feito = repo.verificar("nao-existe..HEAD")

    assert feito.returncode == 2
    assert "COMMITS_OK" not in feito.stdout


def test_corte_imprime_o_hash_da_constante(repo):
    feito = repo.verificar("--corte")

    assert feito.returncode == 0, feito.stderr
    assert feito.stdout == CORTE_REAL + "\n"


def test_corte_com_argumento_a_mais_termina_com_2(repo):
    feito = repo.verificar("--corte", "HEAD")

    assert feito.returncode == 2
    assert CORTE_REAL not in feito.stdout


# Modo --mensagem


def _mensagem(repo: Repo, conteudo: str, nome: str = "COMMIT_EDITMSG") -> Path:
    arquivo = repo.pasta.parent / nome
    arquivo.write_bytes(conteudo.encode("utf-8"))
    return arquivo


def test_mensagem_valida_com_comentarios_do_git(repo):
    arquivo = _mensagem(
        repo,
        "\n\n# Please enter the commit message for your changes.\n"
        f"{VALIDA}\n\n# On branch main\n# Changes to be committed:\n#\tnew file: x\n",
    )

    feito = repo.verificar("--mensagem", str(arquivo))

    assert feito.returncode == 0, feito.stderr
    assert feito.stdout.strip() == "COMMITS_OK n=1"


def test_mensagem_invalida_depois_dos_comentarios(repo):
    arquivo = _mensagem(repo, "# comentário\n\nAdiciona a Lambda.\n# outro comentário\n")

    feito = repo.verificar("--mensagem", str(arquivo))

    assert feito.returncode == 1
    assert "Adiciona a Lambda." in feito.stderr
    assert "Motivo:" in feito.stderr


def test_mensagem_ignora_o_diff_do_commit_verbose(repo):
    arquivo = _mensagem(
        repo,
        "feat(redshift)!: troca o schema\n\n"
        "# ------------------------ >8 ------------------------\n"
        "BREAKING CHANGE: isto está no diff, não na mensagem\n",
    )

    feito = repo.verificar("--mensagem", str(arquivo))

    assert feito.returncode == 1


def test_mensagem_com_crlf(repo):
    arquivo = _mensagem(repo, f"{VALIDA}\r\n\r\nCorpo explicando o porquê.\r\n")

    feito = repo.verificar("--mensagem", str(arquivo))

    assert feito.returncode == 0, feito.stderr


def test_mensagem_so_com_comentarios_falha(repo):
    arquivo = _mensagem(repo, "# só comentário\n\n")

    feito = repo.verificar("--mensagem", str(arquivo))

    assert feito.returncode == 1


def test_mensagem_de_arquivo_inexistente_termina_com_2(repo):
    feito = repo.verificar("--mensagem", str(repo.pasta.parent / "nao-existe"))

    assert feito.returncode == 2


@pytest.mark.parametrize("mensagem", VALIDAS)
def test_modo_mensagem_aceita_as_validas(repo, mensagem):
    feito = repo.verificar("--mensagem", str(_mensagem(repo, mensagem + "\n")))

    assert feito.returncode == 0, feito.stderr


@pytest.mark.parametrize("caso", list(INVALIDAS))
def test_modo_mensagem_recusa_as_invalidas(repo, caso):
    feito = repo.verificar("--mensagem", str(_mensagem(repo, INVALIDAS[caso] + "\n")))

    assert feito.returncode == 1, feito.stdout
    assert "COMMITS_OK" not in feito.stdout
    assert "Motivo:" in feito.stderr


def test_co_authored_by_tem_motivo_proprio(repo):
    texto = INVALIDAS["Co-Authored-By"] + "\n# comentário do Git\n"

    feito = repo.verificar("--mensagem", str(_mensagem(repo, texto)))

    assert feito.returncode == 1
    assert "Co-Authored-By" in feito.stderr


@pytest.mark.parametrize("mensagem", DO_GIT)
def test_mensagem_gerada_pelo_git_passa(repo, mensagem):
    feito = repo.verificar("--mensagem", str(_mensagem(repo, mensagem + "\n")))

    assert feito.returncode == 0, feito.stderr


# Hook


@pytest.fixture
def repo_com_hook(repo) -> Repo:
    (repo.pasta / ".githooks").mkdir()
    (repo.pasta / "scripts").mkdir()
    shutil.copyfile(HOOK, repo.pasta / ".githooks" / "commit-msg")
    shutil.copyfile(SCRIPT, repo.pasta / "scripts" / "verificar-commits.sh")
    for arquivo in (".githooks/commit-msg", "scripts/verificar-commits.sh"):
        os.chmod(repo.pasta / arquivo, 0o755)
    return repo


def test_hook_recusa_mensagem_fora_do_padrao(repo_com_hook):
    repo = repo_com_hook

    feito = repo.git("commit", "--allow-empty", "-q", "-m", "Adiciona a Lambda.", hooks=".githooks")

    assert feito.returncode != 0
    assert "Mensagem fora do padrão do AGENTS.md" in feito.stderr
    assert repo.git("rev-parse", "--verify", "-q", "HEAD").returncode != 0


def test_hook_aceita_mensagem_no_padrao(repo_com_hook):
    repo = repo_com_hook

    feito = repo.git("commit", "--allow-empty", "-q", "-m", VALIDA, hooks=".githooks")

    assert feito.returncode == 0, feito.stderr
    assert repo._ok("log", "-1", "--format=%s") == VALIDA


# O passo do push no CI


def _rodar_passo_do_push(repo: Repo, antes: str, depois: str) -> str:
    """Roda o run do passo com um script falso que ecoa o intervalo e um corte falso."""
    workflow = yaml.safe_load((RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    [passo] = [p for p in workflow["jobs"]["commits"]["steps"] if p.get("name") == "Confere os commits do push"]
    (repo.pasta / "scripts").mkdir(exist_ok=True)
    falso = repo.pasta / "scripts" / "verificar-commits.sh"
    falso.write_bytes(
        b'#!/usr/bin/env bash\n'
        b'if [ "$1" = --corte ]; then echo CORTE_FALSO; exit 0; fi\n'
        b'echo "INTERVALO=$1"\n'
    )
    # O passo chama o script direto: sem o bit, o Linux recusa com Permission denied.
    falso.chmod(0o755)
    feito = subprocess.run(
        # Com as opções que o GitHub usa num run com bash: -e e -o pipefail.
        [_bash(), "--noprofile", "--norc", "-eo", "pipefail", "-c", passo["run"]],
        cwd=repo.pasta,
        env=_ambiente() | {"ANTES": antes, "DEPOIS": depois},
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert feito.returncode == 0, feito.stderr
    return feito.stdout.strip()


def test_push_confere_before_ate_after(repo):
    antes = repo.commit(VALIDA)
    depois = repo.commit(VALIDA)

    assert _rodar_passo_do_push(repo, antes, depois) == f"INTERVALO={antes}..{depois}"


def test_push_de_branch_novo_confere_desde_o_corte(repo):
    depois = repo.commit(VALIDA)

    assert _rodar_passo_do_push(repo, "0" * 40, depois) == f"INTERVALO=CORTE_FALSO..{depois}"


def test_push_com_before_fora_do_clone_confere_desde_o_corte(repo):
    depois = repo.commit(VALIDA)

    assert _rodar_passo_do_push(repo, "1" * 40, depois) == f"INTERVALO=CORTE_FALSO..{depois}"


# Os arquivos


@pytest.mark.parametrize("arquivo", [SCRIPT, HOOK])
def test_arquivo_usa_lf_e_as_opcoes_do_contrato(arquivo):
    corpo = arquivo.read_bytes()

    assert b"\r" not in corpo
    assert corpo.startswith(b"#!/usr/bin/env bash\n")
    assert b"set -euo pipefail\n" in corpo


@pytest.mark.parametrize("caminho", ["scripts/verificar-commits.sh", ".githooks/commit-msg"])
def test_arquivo_e_executavel_no_git(caminho):
    feito = subprocess.run(
        ["git", "ls-files", "-s", "--", caminho],
        cwd=RAIZ,
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    assert feito.stdout.startswith("100755 "), feito.stdout


def test_hook_reaproveita_o_script():
    corpo = HOOK.read_text(encoding="utf-8")

    assert 'scripts/verificar-commits.sh" --mensagem "$1"' in corpo
    assert "TIPOS" not in corpo
    assert "ingestao" not in corpo


def test_corte_fica_numa_constante_com_comentario():
    linhas = SCRIPT.read_text(encoding="utf-8").splitlines()
    indice = linhas.index(LINHA_DO_CORTE.strip())

    assert linhas[indice - 1].startswith("#")
    assert sum(CORTE_REAL[:7] in linha for linha in linhas) == 1
