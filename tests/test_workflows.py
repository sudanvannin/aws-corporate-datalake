"""Lê os workflows como YAML de verdade. Isto não executa nada no GitHub."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

RAIZ = Path(__file__).parent.parent
WORKFLOWS = RAIZ / ".github" / "workflows"
NOMES = ["ci.yml", "dbt-gold.yml"]
USES_FIXADO = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
LINHA_FIXADA = re.compile(r"^\s*(- )?uses: \S+@[0-9a-f]{40} # v\d+\.\d+\.\d+\s*$")


def _texto(nome: str) -> str:
    return (WORKFLOWS / nome).read_text(encoding="utf-8")


def _workflow(nome: str) -> dict[Any, Any]:
    return yaml.safe_load(_texto(nome))


def _gatilhos(workflow: dict[Any, Any]) -> set[str]:
    # No YAML 1.1 do PyYAML, a chave `on` vira o booleano True.
    return set(workflow[True])


def _todos_os_uses(workflow: dict[Any, Any]) -> list[str]:
    usos = []
    for job in workflow["jobs"].values():
        if "uses" in job:
            usos.append(job["uses"])
        usos += [passo["uses"] for passo in job.get("steps", []) if "uses" in passo]
    return usos


CI = _workflow("ci.yml")
GOLD = _workflow("dbt-gold.yml")
PASSOS_GOLD = GOLD["jobs"]["gold"]["steps"]


def _comandos(job: dict[str, Any]) -> str:
    return "\n".join(passo.get("run", "") for passo in job["steps"])


def _passo_que_usa(passos: list[dict[str, Any]], action: str) -> dict[str, Any]:
    encontrados = [p for p in passos if p.get("uses", "").startswith(f"{action}@")]
    assert len(encontrados) == 1, action
    return encontrados[0]


# Os dois workflows


@pytest.mark.parametrize("nome", NOMES)
def test_actions_fixadas_por_sha_de_40_caracteres(nome):
    usos = _todos_os_uses(_workflow(nome))
    assert usos
    assert not [uso for uso in usos if not USES_FIXADO.match(uso)]


@pytest.mark.parametrize("nome", NOMES)
def test_cada_action_traz_a_versao_em_comentario(nome):
    linhas = [linha for linha in _texto(nome).splitlines() if re.match(r"^\s*(- )?uses:", linha)]
    assert linhas
    assert not [linha for linha in linhas if not LINHA_FIXADA.match(linha)]


@pytest.mark.parametrize("nome", NOMES)
def test_sem_segredo(nome):
    texto = _texto(nome)
    assert "secrets." not in texto
    assert "secrets[" not in texto
    assert "aws-access-key-id" not in texto
    assert "aws-secret-access-key" not in texto


@pytest.mark.parametrize("nome", NOMES)
def test_nenhuma_expressao_de_contexto_dentro_de_comando(nome):
    """Uma expressão dentro de `run` é colada no shell antes de ele rodar."""
    for job in _workflow(nome)["jobs"].values():
        assert "${{" not in _comandos(job)


@pytest.mark.parametrize("nome", NOMES)
def test_checkout_nao_guarda_o_token(nome):
    for job in _workflow(nome)["jobs"].values():
        checkout = _passo_que_usa(job["steps"], "actions/checkout")
        assert checkout["with"]["persist-credentials"] is False


# CI


def test_ci_roda_em_push_e_pull_request():
    assert _gatilhos(CI) == {"push", "pull_request"}


def test_ci_so_le_o_conteudo():
    assert CI["permissions"] == {"contents": "read"}
    # Um job só pode repetir a permissão do workflow, nunca ampliá-la.
    assert not [
        job for job in CI["jobs"].values() if job.get("permissions", {"contents": "read"}) != {"contents": "read"}
    ]
    assert "id-token" not in _texto("ci.yml")


def test_ci_sem_acesso_a_aws():
    texto = _texto("ci.yml")
    assert "configure-aws-credentials" not in texto
    assert "vars." not in texto


def test_job_de_testes():
    job = CI["jobs"]["testes"]
    python = _passo_que_usa(job["steps"], "actions/setup-python")
    assert python["with"]["python-version"] == "3.12"
    comandos = _comandos(job)
    assert "-r requirements-dev.txt" in comandos
    assert "pytest" in comandos


def test_job_do_terraform():
    job = CI["jobs"]["terraform"]
    terraform = _passo_que_usa(job["steps"], "hashicorp/setup-terraform")
    assert terraform["with"]["terraform_version"] == "1.6.0"
    comandos = [passo["run"] for passo in job["steps"] if "run" in passo]
    assert comandos == [
        "terraform fmt -check -recursive infra/terraform",
        "terraform -chdir=infra/terraform init -backend=false -input=false",
        "terraform -chdir=infra/terraform validate",
    ]
    assert not re.search(r"\b(plan|apply|destroy)\b", _texto("ci.yml"))


def test_job_do_dbt():
    job = CI["jobs"]["dbt"]
    comandos = _comandos(job)
    assert "python -m venv .venv\n" in comandos
    assert "python -m venv .venv-dbt\n" in comandos
    assert ".venv/bin/python -m pip install -r requirements-dev.txt" in comandos
    assert ".venv-dbt/bin/python -m pip install -r requirements-dbt.txt" in comandos
    assert job["steps"][-1]["run"] == "scripts/testar-dbt-local.sh"


COMMITS = CI["jobs"]["commits"]


def _passo_chamado(nome: str) -> dict[str, Any]:
    encontrados = [p for p in COMMITS["steps"] if p.get("name") == nome]
    assert len(encontrados) == 1, nome
    return encontrados[0]


def test_job_de_commits_so_le_o_conteudo():
    assert COMMITS["permissions"] == {"contents": "read"}


def test_job_de_commits_busca_o_historico_todo():
    checkout = _passo_que_usa(COMMITS["steps"], "actions/checkout")
    assert checkout["with"] == {"fetch-depth": 0, "persist-credentials": False}


def test_job_de_commits_fixa_as_actions_por_sha():
    usos = [passo["uses"] for passo in COMMITS["steps"] if "uses" in passo]
    assert usos
    assert not [uso for uso in usos if not USES_FIXADO.match(uso)]


def test_job_de_commits_sem_segredo_e_sem_aws():
    texto = yaml.safe_dump(COMMITS, allow_unicode=True)
    assert "secrets." not in texto
    assert "secrets[" not in texto
    assert "aws" not in texto.lower()
    assert "id-token" not in texto


def test_job_de_commits_no_pull_request_confere_a_base_ate_o_head():
    passo = _passo_chamado("Confere os commits do pull request")
    assert passo["if"] == "github.event_name == 'pull_request'"
    assert passo["env"] == {"BASE_REF": "${{ github.base_ref }}"}
    assert passo["run"] == 'scripts/verificar-commits.sh "origin/$BASE_REF..HEAD"'


def test_job_de_commits_no_push_confere_before_ate_after():
    passo = _passo_chamado("Confere os commits do push")
    assert passo["if"] == "github.event_name == 'push'"
    assert passo["env"] == {
        "ANTES": "${{ github.event.before }}",
        "DEPOIS": "${{ github.event.after }}",
    }
    comandos = passo["run"]
    assert '[[ "$ANTES" =~ ^0+$ ]]' in comandos
    assert 'ANTES="$(scripts/verificar-commits.sh --corte)"\n' in comandos
    assert comandos.rstrip().endswith('scripts/verificar-commits.sh "$ANTES..$DEPOIS"')


def test_hash_de_corte_fica_so_no_script():
    script = (RAIZ / "scripts" / "verificar-commits.sh").read_text(encoding="utf-8")
    [corte] = re.findall(r'^CORTE="([0-9a-f]{40})"$', script, re.MULTILINE)
    texto = _texto("ci.yml")
    assert corte[:7] not in texto
    # Nenhum hash, curto ou longo, fora dos SHAs das actions, que vêm depois de @.
    assert not re.findall(r"(?<![@0-9a-f])[0-9a-f]{7,40}(?![0-9a-f])", texto)


def test_job_de_commits_so_tem_os_passos_do_contrato():
    assert len(COMMITS["steps"]) == 3
    assert not [passo for passo in COMMITS["steps"] if "continue-on-error" in passo]
    assert "continue-on-error" not in COMMITS


def test_teste_do_spark_fica_de_fora():
    assert "testar-spark-local" not in _texto("ci.yml")
    assert "smoke-local" not in _texto("ci.yml")


# Gold


def test_gold_so_com_workflow_dispatch():
    assert _gatilhos(GOLD) == {"workflow_dispatch"}
    assert "schedule" not in _texto("dbt-gold.yml")


def test_gold_tem_so_as_permissoes_do_contrato():
    assert GOLD["permissions"] == {"id-token": "write", "contents": "read"}
    assert list(GOLD["jobs"]) == ["gold"]
    assert "permissions" not in GOLD["jobs"]["gold"]


def test_gold_falha_fora_da_main_antes_de_qualquer_outro_passo():
    bloqueio = PASSOS_GOLD[0]
    assert bloqueio["if"] == "github.ref != 'refs/heads/main'"
    assert "exit 1" in bloqueio["run"]
    # Um `if` no job pularia a execução em vez de falhar.
    assert "if" not in GOLD["jobs"]["gold"]
    # Um passo com `if: always()` ou `continue-on-error` passaria por cima da falha.
    assert not [passo for passo in PASSOS_GOLD[1:] if "if" in passo]
    assert not [passo for passo in PASSOS_GOLD if "continue-on-error" in passo]


def test_gold_nao_usa_environment():
    """Com environment, o sub do token muda, e a confiança da role recusa."""
    assert "environment" not in GOLD["jobs"]["gold"]


def test_gold_assume_a_role_por_oidc_com_sessao_de_uma_hora():
    credenciais = _passo_que_usa(PASSOS_GOLD, "aws-actions/configure-aws-credentials")
    assert credenciais["with"] == {
        "role-to-assume": "${{ vars.AWS_DBT_ROLE_ARN }}",
        "aws-region": "us-east-1",
        "role-duration-seconds": 3600,
    }


def test_gold_passa_as_variaveis_do_profile_por_vars():
    profiles = (RAIZ / "dbt" / "profiles.yml").read_text(encoding="utf-8")
    fontes = (RAIZ / "dbt" / "models" / "fontes.yml").read_text(encoding="utf-8")
    exigidas = set(re.findall(r"env_var\('(\w+)'\)", profiles))
    assert exigidas == {
        "DBT_ATHENA_WORK_GROUP",
        "DBT_ATHENA_S3_STAGING_DIR",
        "DBT_ATHENA_S3_DATA_DIR",
    }
    ambiente = PASSOS_GOLD[-1]["env"]
    for nome in exigidas:
        assert ambiente[nome] == f"${{{{ vars.{nome} }}}}"
    # Opcional no dbt, e mesmo assim uma variável não definida não pode chegar vazia.
    assert re.search(r"env_var\('DBT_SILVER_SCHEMA', 'corp_datalake_silver'\)", fontes)
    assert ambiente["DBT_SILVER_SCHEMA"] == "${{ vars.DBT_SILVER_SCHEMA || 'corp_datalake_silver' }}"
    assert set(ambiente) == exigidas | {"DBT_SILVER_SCHEMA"}


def test_gold_roda_o_dbt_da_raiz_no_athena_com_limite_de_tempo():
    job = GOLD["jobs"]["gold"]
    assert job["timeout-minutes"] == 30
    ultimo = PASSOS_GOLD[-1]
    assert ultimo["run"] == (
        ".venv-dbt/bin/dbt build --project-dir dbt --profiles-dir dbt --target athena"
    )
    assert "working-directory" not in ultimo
    assert "defaults" not in GOLD
    assert "defaults" not in job


def test_gold_assume_a_role_antes_de_rodar_o_dbt():
    indices = {passo.get("uses", passo.get("name", "")).split("@")[0]: i for i, passo in enumerate(PASSOS_GOLD)}
    assert indices["aws-actions/configure-aws-credentials"] < indices["Roda a gold no Athena"]
