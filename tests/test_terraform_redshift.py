"""Confere o que está declarado para o Redshift nos arquivos .tf. Isto não avalia um plano."""

from collections import defaultdict
from pathlib import Path
from typing import Any

import hcl2
import pytest
from hcl2.utils import SerializationOptions

TERRAFORM = Path(__file__).parent.parent / "infra" / "terraform"
OPCOES = SerializationOptions(with_comments=False, explicit_blocks=False, strip_string_quotes=True)
CONDICIONAL = "${var.redshift_enabled ? 1 : 0}"
CATALOGO_ATHENA = "arn:aws:athena:${var.aws_region}:${local.account_id}:datacatalog/AwsDataCatalog"
ACOES_CATALOGO = {
    "athena:ListDatabases",
    "athena:ListTableMetadata",
    "athena:GetTableMetadata",
    "athena:GetDataCatalog",
}


def _blocos(arquivos: list[Path]) -> dict[str, list[Any]]:
    blocos: dict[str, list[Any]] = defaultdict(list)
    for arquivo in arquivos:
        with arquivo.open(encoding="utf-8") as texto:
            for tipo, conteudo in hcl2.load(texto, serialization_options=OPCOES).items():
                blocos[tipo].extend(conteudo)
    return blocos


def _por_tipo(blocos: dict[str, list[Any]], bloco: str) -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (tipo, nome): corpo
        for item in blocos[bloco]
        for tipo, nomes in item.items()
        for nome, corpo in nomes.items()
    }


BLOCOS = _blocos(sorted(TERRAFORM.glob("*.tf")))
RECURSOS = _por_tipo(BLOCOS, "resource")
DADOS = _por_tipo(BLOCOS, "data")
VARIAVEIS = {nome: corpo for item in BLOCOS["variable"] for nome, corpo in item.items()}
SAIDAS = {nome: corpo for item in BLOCOS["output"] for nome, corpo in item.items()}
LOCAIS = {nome: valor for item in BLOCOS["locals"] for nome, valor in item.items()}

ARQUIVO_REDSHIFT = _blocos([TERRAFORM / "redshift.tf"])
NAMESPACE = RECURSOS["aws_redshiftserverless_namespace", "demo"]
WORKGROUP = RECURSOS["aws_redshiftserverless_workgroup", "demo"]
LIMITE = RECURSOS["aws_redshiftserverless_usage_limit", "demo"]
ROLE = RECURSOS["aws_iam_role", "redshift"]
POLITICA_ROLE = RECURSOS["aws_iam_role_policy", "redshift"]
CONFIANCA = DADOS["aws_iam_policy_document", "assume_redshift"]
PERMISSOES = DADOS["aws_iam_policy_document", "redshift"]
ANALISTA = DADOS["aws_iam_policy_document", "analyst"]["statement"]


# Desligado por padrão


def test_redshift_enabled_e_bool_e_comeca_desligado():
    variavel = VARIAVEIS["redshift_enabled"]
    assert variavel["type"] == "bool"
    assert variavel["default"] is False


def test_todo_bloco_de_redshift_tf_tem_o_count_condicional():
    blocos = {
        **_por_tipo(ARQUIVO_REDSHIFT, "resource"),
        **_por_tipo(ARQUIVO_REDSHIFT, "data"),
    }
    assert set(blocos) == {
        ("aws_vpc", "padrao"),
        ("aws_subnets", "padrao"),
        ("aws_security_group", "padrao"),
        ("aws_redshiftserverless_namespace", "demo"),
        ("aws_redshiftserverless_workgroup", "demo"),
        ("aws_redshiftserverless_usage_limit", "demo"),
    }
    for chave, corpo in blocos.items():
        assert corpo["count"] == CONDICIONAL, chave


def test_redshift_tf_so_tem_recursos_e_dados():
    assert set(ARQUIVO_REDSHIFT) == {"resource", "data"}


@pytest.mark.parametrize("corpo", [ROLE, POLITICA_ROLE, CONFIANCA, PERMISSOES])
def test_role_tem_o_mesmo_count(corpo):
    assert corpo["count"] == CONDICIONAL


def test_nenhum_outro_recurso_do_redshift_fora_do_condicional():
    tipos = {tipo for tipo, _ in RECURSOS if "redshift" in tipo}
    assert tipos == {
        "aws_redshiftserverless_namespace",
        "aws_redshiftserverless_workgroup",
        "aws_redshiftserverless_usage_limit",
    }
    for (tipo, nome), corpo in RECURSOS.items():
        if "redshift" in tipo or "redshift" in nome:
            assert corpo["count"] == CONDICIONAL, (tipo, nome)


# Rede


def test_rede_vem_da_vpc_padrao():
    assert DADOS["aws_vpc", "padrao"]["default"] is True
    filtro = DADOS["aws_subnets", "padrao"]["filter"][0]
    assert filtro["name"] == "vpc-id"
    assert filtro["values"] == ["${data.aws_vpc.padrao[0].id}"]
    grupo = DADOS["aws_security_group", "padrao"]
    assert grupo["name"] == "default"
    assert grupo["vpc_id"] == "${data.aws_vpc.padrao[0].id}"


@pytest.mark.parametrize(
    "tipo",
    [
        "aws_vpc",
        "aws_subnet",
        "aws_nat_gateway",
        "aws_security_group",
        "aws_kms_key",
        "aws_glue_crawler",
    ],
)
def test_nenhum_recurso_de_rede_ou_com_custo_fixo(tipo):
    assert not [chave for chave in RECURSOS if chave[0] == tipo]


# Namespace


def test_namespace_do_contrato():
    assert NAMESPACE["namespace_name"] == "${var.project}"
    assert NAMESPACE["db_name"] == "demo"
    assert NAMESPACE["admin_username"] == "admin_demo"
    assert NAMESPACE["iam_roles"] == ["${aws_iam_role.redshift[0].arn}"]
    assert NAMESPACE["default_iam_role_arn"] == "${aws_iam_role.redshift[0].arn}"


def test_senha_e_gerenciada_e_nao_passa_pelo_terraform():
    assert NAMESPACE["manage_admin_password"] is True
    assert "admin_user_password" not in NAMESPACE
    assert "admin_user_password_wo" not in NAMESPACE


def test_sem_chave_kms_propria():
    assert "kms_key_id" not in NAMESPACE
    assert "admin_password_secret_kms_key_id" not in NAMESPACE


# Workgroup e limite de uso


def test_workgroup_do_contrato():
    assert WORKGROUP["workgroup_name"] == "${var.project}"
    assert WORKGROUP["namespace_name"] == (
        "${aws_redshiftserverless_namespace.demo[0].namespace_name}"
    )
    assert WORKGROUP["base_capacity"] == 4
    assert WORKGROUP["publicly_accessible"] is False
    assert WORKGROUP["enhanced_vpc_routing"] is False
    assert WORKGROUP["subnet_ids"] == "${data.aws_subnets.padrao[0].ids}"
    assert WORKGROUP["security_group_ids"] == ["${data.aws_security_group.padrao[0].id}"]


def test_max_capacity_vem_da_variavel():
    assert WORKGROUP["max_capacity"] == "${var.redshift_max_capacity}"


def test_redshift_max_capacity_comeca_em_4_e_nao_aceita_menos():
    variavel = VARIAVEIS["redshift_max_capacity"]
    assert variavel["type"] == "number"
    assert variavel["default"] == 4
    assert variavel["validation"][0]["condition"] == "${var.redshift_max_capacity >= 4}"


def test_limite_de_uso_e_a_trava():
    assert LIMITE["resource_arn"] == "${aws_redshiftserverless_workgroup.demo[0].arn}"
    assert LIMITE["usage_type"] == "serverless-compute"
    assert LIMITE["period"] == "daily"
    assert LIMITE["amount"] == 2
    assert LIMITE["breach_action"] == "deactivate"


# Role do Redshift


def test_role_tem_o_nome_do_contrato_e_a_politica_e_dela():
    assert ROLE["name"] == "${var.project}-redshift"
    assert ROLE["assume_role_policy"] == (
        "${data.aws_iam_policy_document.assume_redshift[0].json}"
    )
    assert POLITICA_ROLE["role"] == "${aws_iam_role.redshift[0].id}"
    assert POLITICA_ROLE["policy"] == "${data.aws_iam_policy_document.redshift[0].json}"


def test_confianca_so_nos_dois_servicos_do_redshift_e_na_conta():
    statements = CONFIANCA["statement"]
    assert len(statements) == 1
    assert statements[0]["actions"] == ["sts:AssumeRole"]
    assert statements[0]["principals"] == [
        {
            "type": "Service",
            "identifiers": ["redshift.amazonaws.com", "redshift-serverless.amazonaws.com"],
        }
    ]
    assert statements[0]["condition"] == [
        {
            "test": "StringEquals",
            "variable": "aws:SourceAccount",
            "values": ["${local.account_id}"],
        }
    ]


def test_permissoes_da_role_sao_exatamente_as_do_contrato():
    por_recurso = {tuple(s["resources"]): s["actions"] for s in PERMISSOES["statement"]}
    assert por_recurso == {
        (
            "${local.glue_catalog_arn}",
            "${local.glue_gold_database_arn}",
            "${local.glue_gold_tables_arn}",
        ): "${local.glue_read_actions}",
        ("${local.gold_arn}",): ["s3:ListBucket", "s3:GetBucketLocation"],
        ("${local.gold_arn}/*",): ["s3:GetObject"],
    }
    assert not [s for s in PERMISSOES["statement"] if s.get("effect") == "Deny"]


@pytest.mark.parametrize("camada", ["silver", "raw", "results", "athena-results"])
def test_role_nao_alcanca_outra_camada(camada):
    assert camada not in str(PERMISSOES)


def test_glue_read_actions_continua_so_de_leitura():
    assert all(acao.startswith("glue:Get") for acao in LOCAIS["glue_read_actions"])


# Role analyst


def _acoes(statement: dict[str, Any]) -> list[str]:
    acoes = statement["actions"]
    return acoes if isinstance(acoes, list) else []


def test_analyst_ganha_as_acoes_de_metadados_so_no_catalogo():
    com_as_acoes = [s for s in ANALISTA if ACOES_CATALOGO & set(_acoes(s))]
    assert len(com_as_acoes) == 1
    assert set(com_as_acoes[0]["actions"]) == ACOES_CATALOGO
    assert com_as_acoes[0]["resources"] == [CATALOGO_ATHENA]
    assert com_as_acoes[0].get("effect") != "Deny"


def test_analyst_mantem_as_demais_permissoes():
    assert [(s["actions"], s["resources"], s.get("effect")) for s in ANALISTA[:-1]] == [
        (
            [
                "athena:StartQueryExecution",
                "athena:StopQueryExecution",
                "athena:GetQueryExecution",
                "athena:GetQueryResults",
                "athena:GetWorkGroup",
            ],
            ["${aws_athena_workgroup.datalake.arn}"],
            None,
        ),
        ("${local.glue_read_actions}", "${local.glue_catalog_arns}", None),
        (
            ["s3:ListBucket", "s3:GetBucketLocation"],
            ["${local.silver_arn}", "${local.gold_arn}", "${local.results_arn}"],
            None,
        ),
        (["s3:GetObject"], ["${local.silver_arn}/*", "${local.gold_arn}/*"], None),
        (["s3:GetObject"], ["${local.silver_arn}/_quarentena/*"], "Deny"),
        (
            ["s3:GetObject", "s3:PutObject", "s3:AbortMultipartUpload"],
            ["${local.results_arn}/*"],
            None,
        ),
    ]


# Saídas


@pytest.mark.parametrize(
    ("saida", "valor"),
    [
        ("redshift_workgroup", "${one(aws_redshiftserverless_workgroup.demo[*].workgroup_name)}"),
        ("redshift_database", "${one(aws_redshiftserverless_namespace.demo[*].db_name)}"),
        (
            "redshift_admin_secret_arn",
            "${one(aws_redshiftserverless_namespace.demo[*].admin_password_secret_arn)}",
        ),
    ],
)
def test_saidas_usam_one_para_dar_null_quando_desligado(saida, valor):
    assert SAIDAS[saida]["value"] == valor
