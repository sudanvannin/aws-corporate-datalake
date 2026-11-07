"""Confere o que está declarado nos arquivos .tf da fase 3. Isto não avalia um plano."""

import io
import os
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import hcl2
import pytest
from hcl2.utils import SerializationOptions

RAIZ = Path(__file__).parent.parent
TERRAFORM = RAIZ / "infra" / "terraform"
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
LAMBDAS = LOCAIS["lambdas"]
FUNCAO = RECURSOS["aws_lambda_function", "pipeline"]


def _statements(documento: str) -> list[dict[str, Any]]:
    return DADOS["aws_iam_policy_document", documento]["statement"]


# Agendamento


def test_agendamento_desligado_por_padrao():
    variavel = VARIAVEIS["pipeline_schedule_state"]
    assert variavel["default"] == "DISABLED"
    assert 'contains(["ENABLED", "DISABLED"], var.pipeline_schedule_state)' in (
        variavel["validation"][0]["condition"]
    )
    agendamento = RECURSOS["aws_scheduler_schedule", "pipeline"]
    assert agendamento["state"] == "${var.pipeline_schedule_state}"


def test_agendamento_tem_o_cron_o_fuso_e_nenhuma_janela():
    agendamento = RECURSOS["aws_scheduler_schedule", "pipeline"]
    assert agendamento["name"] == "${var.project}-pipeline"
    assert agendamento["schedule_expression"] == "cron(0 6 * * ? *)"
    assert agendamento["schedule_expression_timezone"] == "America/Sao_Paulo"
    assert agendamento["flexible_time_window"][0]["mode"] == "OFF"
    alvo = agendamento["target"][0]
    assert alvo["arn"] == "${aws_sfn_state_machine.pipeline.arn}"
    assert alvo["role_arn"] == "${aws_iam_role.scheduler.arn}"


# Lambdas


def test_transformacao_usa_a_layer_e_ingestao_nao():
    assert FUNCAO["layers"] == "${each.value.layers}"
    assert LAMBDAS["transformacao"]["layers"] == ["${var.pandas_layer_arn}"]
    assert LAMBDAS["ingestao"]["layers"] == []
    assert VARIAVEIS["pandas_layer_arn"]["default"] == (
        "arn:aws:lambda:us-east-1:336392948345:layer:AWSSDKPandas-Python312:32"
    )


def test_runtime_e_arquitetura():
    assert FUNCAO["runtime"] == "python3.12"
    assert FUNCAO["architectures"] == ["x86_64"]
    assert FUNCAO["function_name"] == "${var.project}-${each.key}"


@pytest.mark.parametrize(
    ("nome", "handler", "role", "memoria", "timeout", "ambiente"),
    [
        ("ingestao", "datalake.ingestao.handler", "ingest", 256, 120, {"BUCKET_RAW"}),
        (
            "transformacao",
            "datalake.transformacao.handler",
            "transform",
            1024,
            300,
            {"BUCKET_RAW", "BUCKET_SILVER", "GLUE_DATABASE_SILVER"},
        ),
    ],
)
def test_contrato_das_funcoes(nome, handler, role, memoria, timeout, ambiente):
    funcao = LAMBDAS[nome]
    assert funcao["handler"] == handler
    assert funcao["role_arn"] == f"${{aws_iam_role.{role}.arn}}"
    assert funcao["memory_size"] == memoria
    assert funcao["timeout"] == timeout
    assert set(funcao["environment"]) == ambiente


def test_grupos_de_log_com_retencao_de_sete_dias():
    grupo = RECURSOS["aws_cloudwatch_log_group", "lambda"]
    assert grupo["retention_in_days"] == 7
    assert grupo["name"] == "/aws/lambda/${var.project}-${each.key}"
    assert grupo["for_each"] == "${local.lambdas}"
    assert "aws_cloudwatch_log_group.lambda" in str(FUNCAO["depends_on"])


def test_nenhum_recurso_tem_vpc_config():
    assert not [chave for chave, corpo in RECURSOS.items() if "vpc_config" in corpo]


def test_pacote_e_declarado_sem_construcao():
    arquivo = DADOS["archive_file", "lambda"]
    assert arquivo["type"] == "zip"
    assert arquivo["source_dir"] == "${path.module}/../../src"
    assert arquivo["output_path"] == "${path.module}/.build/lambda.zip"
    assert arquivo["excludes"] == ["**/__pycache__/**"]
    assert FUNCAO["source_code_hash"] == "${data.archive_file.lambda.output_base64sha256}"
    assert not [chave for chave in RECURSOS if chave[0] in {"null_resource", "terraform_data"}]


def test_pasta_do_zip_e_ignorada_pelo_git():
    assert "infra/terraform/.build/" in (RAIZ / ".gitignore").read_text(encoding="utf-8").split("\n")


def test_conteudo_do_pacote_com_as_regras_declaradas():
    """Reproduz em Python a raiz e o exclude do archive_file. Não executa o provider."""
    destino = io.BytesIO()
    origem = RAIZ / "src"
    with zipfile.ZipFile(destino, "w") as pacote:
        for pasta, subpastas, arquivos in os.walk(origem):
            subpastas[:] = [nome for nome in subpastas if nome != "__pycache__"]
            for nome in arquivos:
                caminho = Path(pasta) / nome
                pacote.write(caminho, caminho.relative_to(origem).as_posix())

    with zipfile.ZipFile(destino) as pacote:
        nomes = pacote.namelist()
    print("\n".join(sorted(nomes)))
    assert {"datalake/ingestao.py", "datalake/transformacao.py"} <= set(nomes)
    assert not [nome for nome in nomes if "__pycache__" in nome]
    assert not [nome for nome in nomes if nome.startswith(("src/", "/"))]


# Catálogo


def test_nomes_dos_bancos():
    banco = RECURSOS["aws_glue_catalog_database", "camada"]
    assert banco["name"] == "${local.db_prefix}_${each.key}"
    assert banco["for_each"] == '${toset(["silver", "gold"])}'
    assert LOCAIS["db_prefix"] == '${replace(var.project, "-", "_")}'


def test_transformacao_recebe_o_banco_silver():
    ambiente = LAMBDAS["transformacao"]["environment"]
    assert "camada" in ambiente["GLUE_DATABASE_SILVER"]
    assert "silver" in ambiente["GLUE_DATABASE_SILVER"]


def test_recursos_proibidos_nao_existem():
    proibidos = {"aws_glue_crawler", "aws_glue_catalog_table", "aws_kms_key", "aws_nat_gateway"}
    assert not proibidos & {tipo for tipo, _ in RECURSOS}


# Step Functions


def test_maquina_de_estados():
    maquina = RECURSOS["aws_sfn_state_machine", "pipeline"]
    assert maquina["name"] == "${var.project}-pipeline"
    assert maquina["type"] == "STANDARD"
    assert "logging_configuration" not in maquina
    assert maquina["definition"].startswith('${templatefile("${path.module}/pipeline.asl.json"')


# IAM


def test_analista_nao_le_a_quarentena():
    negacoes = [s for s in _statements("analyst") if s.get("effect") == "Deny"]
    assert len(negacoes) == 1
    assert negacoes[0]["actions"] == ["s3:GetObject"]
    assert negacoes[0]["resources"] == ["${local.silver_arn}/_quarentena/*"]


def test_step_functions_so_invoca_as_duas_funcoes():
    statements = _statements("pipeline")
    assert len(statements) == 1
    assert statements[0]["actions"] == ["lambda:InvokeFunction"]
    assert "aws_lambda_function.pipeline" in str(statements[0]["resources"])
    assert "*" not in str(statements[0]["resources"])
    assert "states.amazonaws.com" in str(_statements("assume_pipeline"))


def test_scheduler_so_inicia_a_maquina():
    statements = _statements("scheduler")
    assert len(statements) == 1
    assert statements[0]["actions"] == ["states:StartExecution"]
    assert statements[0]["resources"] == ["${aws_sfn_state_machine.pipeline.arn}"]
    assert "scheduler.amazonaws.com" in str(_statements("assume_scheduler"))


def test_roles_existentes_nao_ganham_acoes():
    acoes_ingest = {acao for s in _statements("ingest") for acao in s["actions"]}
    assert acoes_ingest == {"s3:ListBucket", "s3:PutObject", "s3:AbortMultipartUpload"}

    acoes_transform = str([s["actions"] for s in _statements("transform")])
    assert "iam:" not in acoes_transform
    assert "lambda:" not in acoes_transform
    assert "states:" not in acoes_transform


# Saídas e versões


def test_saidas_novas():
    assert {"state_machine_arn", "lambda_functions", "glue_databases"} <= set(SAIDAS)
    assert {"buckets", "athena_workgroup", "role_arns"} <= set(SAIDAS)


def test_versoes():
    bloco = BLOCOS["terraform"][0]
    assert bloco["required_version"] == ">= 1.6.0"
    provedores = bloco["required_providers"][0]
    assert provedores["archive"]["source"] == "hashicorp/archive"
    assert provedores["aws"]["version"] == "~> 6.0"
