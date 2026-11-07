"""Confere o que está declarado para o dbt nos arquivos .tf. Isto não avalia um plano."""

import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import hcl2
import pytest
from hcl2.utils import SerializationOptions

TERRAFORM = Path(__file__).parent.parent / "infra" / "terraform"
OPCOES = SerializationOptions(with_comments=False, explicit_blocks=False, strip_string_quotes=True)


def _blocos() -> dict[str, list[Any]]:
    blocos: dict[str, list[Any]] = defaultdict(list)
    for arquivo in sorted(TERRAFORM.glob("*.tf")):
        with arquivo.open(encoding="utf-8") as texto:
            for tipo, conteudo in hcl2.load(texto, serialization_options=OPCOES).items():
                blocos[tipo].extend(conteudo)
    return blocos


BLOCOS = _blocos()


def _por_tipo(bloco: str) -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (tipo, nome): corpo
        for item in BLOCOS[bloco]
        for tipo, nomes in item.items()
        for nome, corpo in nomes.items()
    }


RECURSOS = _por_tipo("resource")
DADOS = _por_tipo("data")
VARIAVEIS = {nome: corpo for item in BLOCOS["variable"] for nome, corpo in item.items()}
SAIDAS = {nome: corpo for item in BLOCOS["output"] for nome, corpo in item.items()}
LOCAIS = {nome: valor for item in BLOCOS["locals"] for nome, valor in item.items()}

WORKGROUP = RECURSOS["aws_athena_workgroup", "dbt"]
CONFIGURACAO = WORKGROUP["configuration"][0]
STATEMENTS = DADOS["aws_iam_policy_document", "dbt"]["statement"]
CONFIANCA = DADOS["aws_iam_policy_document", "assume_dbt"]
LIMITE = "${var.athena_query_limit_mb * 1024 * 1024}"

GLUE_LEITURA = {
    "${local.glue_catalog_arn}",
    "${local.glue_silver_database_arn}",
    "${local.glue_silver_tables_arn}",
    "${local.glue_gold_database_arn}",
    "${local.glue_gold_tables_arn}",
}
GLUE_ESCRITA = {
    "glue:CreateTable",
    "glue:UpdateTable",
    "glue:DeleteTable",
    "glue:BatchDeletePartition",
    "glue:DeletePartition",
}


def _statement_com(acao: str) -> dict[str, Any]:
    encontrados = [s for s in STATEMENTS if acao in s["actions"] and s.get("effect") != "Deny"]
    assert len(encontrados) == 1, acao
    return encontrados[0]


def _regex_da_validacao() -> str:
    condicao = VARIAVEIS["github_repository"]["validation"][0]["condition"]
    encontrada = re.search(r'regex\("(.+?)", var\.github_repository\)', condicao)
    assert encontrada, condicao
    return encontrada.group(1)


# Workgroup


def test_workgroup_do_dbt_nao_impoe_a_configuracao():
    assert WORKGROUP["name"] == "${var.project}-dbt"
    assert CONFIGURACAO["enforce_workgroup_configuration"] is False


def test_workgroup_do_dbt_mantem_o_limite_por_consulta_da_mesma_variavel():
    assert CONFIGURACAO["bytes_scanned_cutoff_per_query"] == LIMITE


def test_workgroup_do_dbt_guarda_o_resultado_em_dbt_com_sse_s3():
    resultado = CONFIGURACAO["result_configuration"][0]
    assert resultado["output_location"] == (
        's3://${aws_s3_bucket.layer["athena-results"].bucket}/dbt/'
    )
    assert resultado["encryption_configuration"][0]["encryption_option"] == "SSE_S3"


def test_workgroup_atual_nao_mudou():
    atual = RECURSOS["aws_athena_workgroup", "datalake"]
    assert atual["name"] == "${var.project}"
    configuracao = atual["configuration"][0]
    assert configuracao["enforce_workgroup_configuration"] is True
    assert configuracao["bytes_scanned_cutoff_per_query"] == LIMITE
    assert configuracao["result_configuration"][0]["output_location"] == (
        's3://${aws_s3_bucket.layer["athena-results"].bucket}/'
    )


# Permissões da role


def test_role_tem_o_nome_do_contrato_e_sessao_de_uma_hora():
    role = RECURSOS["aws_iam_role", "dbt"]
    assert role["name"] == "${var.project}-dbt"
    assert role["max_session_duration"] == 3600
    assert RECURSOS["aws_iam_role_policy", "dbt"]["role"] == "${aws_iam_role.dbt.id}"


def test_role_sem_curinga_em_acao():
    for statement in STATEMENTS:
        acoes = statement["actions"]
        assert isinstance(acoes, list) or acoes == "${local.glue_read_actions}"
    acoes = [a for s in STATEMENTS if isinstance(s["actions"], list) for a in s["actions"]]
    acoes += LOCAIS["glue_read_actions"]
    assert acoes
    assert not [acao for acao in acoes if "*" in acao]


def test_role_sem_recurso_aberto():
    recursos = [recurso for s in STATEMENTS for recurso in s["resources"]]
    assert not [r for r in recursos if r == "*" or r.endswith(":*")]
    curingas = {r for r in recursos if "*" in r}
    assert curingas == {
        "${local.silver_arn}/*",
        "${local.silver_arn}/_quarentena/*",
        "${local.gold_arn}/*",
        "${local.results_arn}/dbt/*",
    }


def test_role_nao_tem_outro_servico():
    servicos = {a.split(":")[0] for s in STATEMENTS if isinstance(s["actions"], list) for a in s["actions"]}
    assert servicos == {"athena", "glue", "s3"}


def test_athena_so_no_workgroup_do_dbt():
    statement = _statement_com("athena:StartQueryExecution")
    assert set(statement["actions"]) == {
        "athena:GetWorkGroup",
        "athena:StartQueryExecution",
        "athena:StopQueryExecution",
        "athena:GetQueryExecution",
        "athena:GetQueryResults",
    }
    assert statement["resources"] == ["${aws_athena_workgroup.dbt.arn}"]


def test_glue_le_silver_e_gold():
    leitura = [s for s in STATEMENTS if s["actions"] == "${local.glue_read_actions}"]
    assert len(leitura) == 1
    assert set(leitura[0]["resources"]) == GLUE_LEITURA


def test_escrita_do_glue_so_no_banco_gold():
    statement = _statement_com("glue:CreateTable")
    assert set(statement["actions"]) == GLUE_ESCRITA
    # O catálogo é ancestral obrigatório: sozinho, não alcança a silver.
    assert set(statement["resources"]) == {
        "${local.glue_catalog_arn}",
        "${local.glue_gold_database_arn}",
        "${local.glue_gold_tables_arn}",
    }


def test_arns_do_glue_apontam_para_o_banco_certo():
    assert LOCAIS["glue_catalog_arn"].endswith(":catalog")
    assert LOCAIS["glue_gold_database_arn"] == '${aws_glue_catalog_database.camada["gold"].arn}'
    assert LOCAIS["glue_silver_database_arn"] == '${aws_glue_catalog_database.camada["silver"].arn}'
    assert LOCAIS["glue_gold_tables_arn"].endswith(
        ':table/${aws_glue_catalog_database.camada["gold"].name}/*'
    )
    assert LOCAIS["glue_silver_tables_arn"].endswith(
        ':table/${aws_glue_catalog_database.camada["silver"].name}/*'
    )


def test_sem_criar_nem_apagar_banco():
    acoes = str([s["actions"] for s in STATEMENTS])
    assert "CreateDatabase" not in acoes
    assert "DeleteDatabase" not in acoes


def test_quarentena_e_negada():
    negacoes = [s for s in STATEMENTS if s.get("effect") == "Deny"]
    assert len(negacoes) == 1
    assert negacoes[0]["actions"] == ["s3:GetObject"]
    assert negacoes[0]["resources"] == ["${local.silver_arn}/_quarentena/*"]


def test_s3_de_cada_camada():
    por_recurso = {
        tuple(s["resources"]): set(s["actions"])
        for s in STATEMENTS
        if isinstance(s["actions"], list)
        and s["actions"][0].startswith("s3:")
        and s.get("effect") != "Deny"
    }
    assert por_recurso == {
        ("${local.silver_arn}", "${local.gold_arn}", "${local.results_arn}"): {
            "s3:ListBucket",
            "s3:GetBucketLocation",
        },
        ("${local.silver_arn}/*",): {"s3:GetObject"},
        ("${local.gold_arn}/*",): {
            "s3:GetObject",
            "s3:PutObject",
            "s3:DeleteObject",
            "s3:AbortMultipartUpload",
        },
        ("${local.results_arn}/dbt/*",): {
            "s3:GetObject",
            "s3:PutObject",
            "s3:AbortMultipartUpload",
        },
    }


# Confiança e OIDC


def _statement_oidc() -> dict[str, Any]:
    dinamicos = CONFIANCA["dynamic"]
    assert len(dinamicos) == 1
    return dinamicos[0]["statement"]


def test_conta_assume_a_role_como_a_analyst():
    fixos = CONFIANCA["statement"]
    assert len(fixos) == 1
    assert fixos[0]["actions"] == ["sts:AssumeRole"]
    assert fixos[0]["principals"] == (
        DADOS["aws_iam_policy_document", "assume_analyst"]["statement"][0]["principals"]
    )


def test_github_repository_e_opcional():
    variavel = VARIAVEIS["github_repository"]
    assert variavel["type"] == "string"
    assert variavel["default"] is None
    assert "var.github_repository == null ||" in variavel["validation"][0]["condition"]


@pytest.mark.parametrize("valor", ["dono/repo", "Dono-1/repo.x_y-z"])
def test_validacao_aceita_dono_e_repo(valor):
    assert re.search(_regex_da_validacao(), valor)


@pytest.mark.parametrize(
    "valor", ["", "dono", "dono/", "/repo", "dono/*", "*/repo", "dono/repo/x", "dono/repo:ref:*"]
)
def test_validacao_recusa_outros_formatos(valor):
    assert not re.search(_regex_da_validacao(), valor)


def test_provedor_oidc_condicionado_a_github_repository():
    provedor = RECURSOS["aws_iam_openid_connect_provider", "github"]
    assert provedor["count"] == "${var.github_repository == null ? 0 : 1}"
    assert provedor["url"] == "https://token.actions.githubusercontent.com"
    assert provedor["client_id_list"] == ["sts.amazonaws.com"]


def test_confianca_oidc_condicionada_ao_provedor():
    oidc = _statement_oidc()
    assert oidc["for_each"] == "${aws_iam_openid_connect_provider.github}"
    conteudo = oidc["content"][0]
    assert conteudo["actions"] == ["sts:AssumeRoleWithWebIdentity"]
    assert conteudo["principals"] == [
        {"type": "Federated", "identifiers": ["${statement.value.arn}"]}
    ]


def test_confianca_oidc_exige_aud_e_sub_exatos_sem_curinga():
    condicoes = _statement_oidc()["content"][0]["condition"]
    assert {c["test"] for c in condicoes} == {"StringEquals"}
    valores = {c["variable"]: c["values"] for c in condicoes}
    assert valores == {
        "token.actions.githubusercontent.com:aud": ["sts.amazonaws.com"],
        "token.actions.githubusercontent.com:sub": [
            "repo:${var.github_repository}:ref:refs/heads/main"
        ],
    }
    assert "*" not in str(valores)


# Saídas


@pytest.mark.parametrize(
    ("saida", "valor"),
    [
        ("dbt_role_arn", "${aws_iam_role.dbt.arn}"),
        ("dbt_workgroup", "${aws_athena_workgroup.dbt.name}"),
        (
            "dbt_s3_staging_dir",
            "${aws_athena_workgroup.dbt.configuration[0].result_configuration[0].output_location}",
        ),
        ("dbt_s3_data_dir", 's3://${aws_s3_bucket.layer["gold"].bucket}/'),
    ],
)
def test_saidas_do_dbt(saida, valor):
    assert SAIDAS[saida]["value"] == valor
