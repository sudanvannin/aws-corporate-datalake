"""Confere a definição da Step Functions com os contratos do código, sem chamar a AWS."""

import json
import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from datalake import ingestao, transformacao
from datalake.contratos import TABELAS_SPARK
from datalake.fontes import MOEDAS, TABELAS

TERRAFORM = Path(__file__).parent.parent / "infra" / "terraform"
TEXTO = (TERRAFORM / "pipeline.asl.json").read_text(encoding="utf-8")
ERROS_REPETIDOS = {
    "ErroTransitorio",
    "Lambda.ServiceException",
    "Lambda.AWSLambdaException",
    "Lambda.SdkClientException",
    "Lambda.TooManyRequestsException",
}
ASL = json.loads(TEXTO)
ESTADOS = ASL["States"]


def _todos(estados: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    for nome, estado in estados.items():
        yield nome, estado
        if "ItemProcessor" in estado:
            yield from _todos(estado["ItemProcessor"]["States"])


TODOS = dict(_todos(ESTADOS))
TASKS = {nome: estado for nome, estado in TODOS.items() if estado["Type"] == "Task"}
TASKS_LAMBDA = {n: e for n, e in TASKS.items() if e["Resource"] == "arn:aws:states:::lambda:invoke"}
TASKS_GLUE = {n: e for n, e in TASKS.items() if e["Resource"].startswith("arn:aws:states:::glue:")}


def _task_do_map(nome: str) -> dict[str, Any]:
    processador = ESTADOS[nome]["ItemProcessor"]
    return processador["States"][processador["StartAt"]]


def _sequencia(inicio: str) -> list[str]:
    ordem = [inicio]
    while "Next" in ESTADOS[ordem[-1]]:
        ordem.append(ESTADOS[ordem[-1]]["Next"])
    return ordem


def _cargas() -> dict[str, Any]:
    return ESTADOS["DefinirCargas"]["Parameters"]


def test_ordem_dos_estados_com_e_sem_load_date_informado():
    escolha = ESTADOS[ASL["StartAt"]]
    assert escolha["Type"] == "Choice"
    assert len(escolha["Choices"]) == 1
    assert escolha["Choices"][0]["Variable"] == "$.load_date"
    assert escolha["Choices"][0]["IsPresent"] is True

    resto = [
        "DefinirCargas",
        "IngerirTabelas",
        "IngerirMoedas",
        "TransformarTabelas",
        "TransformarPtax",
        "TransformarVendas",
    ]
    assert _sequencia(escolha["Choices"][0]["Next"]) == ["UsarLoadDateInformado", *resto]
    assert _sequencia(escolha["Default"]) == ["UsarDataDaExecucao", *resto]
    assert ESTADOS["TransformarVendas"]["End"] is True
    assert [nome for nome, estado in ESTADOS.items() if estado.get("End")] == ["TransformarVendas"]


def test_load_date_vem_da_entrada_ou_da_data_utc_de_inicio():
    assert ESTADOS["UsarLoadDateInformado"]["Parameters"] == {"load_date.$": "$.load_date"}
    assert ESTADOS["UsarDataDaExecucao"]["Parameters"] == {
        "load_date.$": "States.ArrayGetItem(States.StringSplit($$.Execution.StartTime, 'T'), 0)"
    }
    assert _cargas()["load_date.$"] == "$.load_date"


def test_tabelas_da_ingestao_sao_as_de_fontes():
    assert sorted(_cargas()["tabelas_ingestao"]) == sorted(TABELAS)
    assert ESTADOS["IngerirTabelas"]["ItemsPath"] == "$.tabelas_ingestao"


def test_transformacao_exclui_exatamente_as_tabelas_spark():
    transformadas = _cargas()["tabelas_transformacao"]
    assert sorted(transformadas) == sorted(set(TABELAS) - TABELAS_SPARK)
    assert len(transformadas) == 21
    assert ESTADOS["TransformarTabelas"]["ItemsPath"] == "$.tabelas_transformacao"


def test_moedas_sao_as_de_fontes():
    assert sorted(_cargas()["moedas"]) == sorted(MOEDAS)
    assert ESTADOS["IngerirMoedas"]["ItemsPath"] == "$.moedas"


@pytest.mark.parametrize(
    ("estado", "campos_aceitos", "fonte", "campo_item", "janela"),
    [
        ("IngerirTabelas", ingestao.CAMPOS_TABELA, "adventureworks", "tabela", {}),
        (
            "IngerirMoedas",
            ingestao.CAMPOS_PTAX,
            "bcb_ptax",
            "moeda",
            {"data_inicial": "2022-01-01", "data_final.$": "$.load_date"},
        ),
        ("TransformarTabelas", transformacao.CAMPOS_TABELA, "adventureworks", "tabela", {}),
    ],
)
def test_evento_dos_maps_tem_o_formato_que_o_handler_aceita(
    estado, campos_aceitos, fonte, campo_item, janela
):
    seletor = ESTADOS[estado]["ItemSelector"]
    assert seletor == {
        "fonte": fonte,
        f"{campo_item}.$": "$$.Map.Item.Value",
        "load_date.$": "$.load_date",
        **janela,
    }
    assert {campo.removesuffix(".$") for campo in seletor} <= campos_aceitos


def test_janela_do_ptax_vai_de_2022_ate_o_load_date_no_handler():
    seletor = ESTADOS["IngerirMoedas"]["ItemSelector"]
    load_date = date(2026, 11, 7)
    evento = {"data_inicial": seletor["data_inicial"], "data_final": load_date.isoformat()}
    assert ingestao._janela(evento, load_date) == (date(2022, 1, 1), load_date)


@pytest.mark.parametrize("estado", ["IngerirTabelas", "TransformarTabelas"])
def test_maps_de_tabelas_limitam_a_concorrencia(estado):
    assert ESTADOS[estado]["MaxConcurrency"] == 4


@pytest.mark.parametrize(
    "estado", ["IngerirTabelas", "IngerirMoedas", "TransformarTabelas", "TransformarVendas"]
)
def test_maps_nao_crescem_o_estado(estado):
    assert ESTADOS[estado]["Type"] == "Map"
    assert "ResultPath" in ESTADOS[estado]
    assert ESTADOS[estado]["ResultPath"] is None
    assert "ToleratedFailurePercentage" not in ESTADOS[estado]
    assert "ToleratedFailureCount" not in ESTADOS[estado]


def test_transformacao_do_ptax_recebe_so_a_fonte():
    payload = ESTADOS["TransformarPtax"]["Parameters"]["Payload"]
    assert payload == {"fonte": "bcb_ptax"}
    assert set(payload) == transformacao.CAMPOS_PTAX


def test_ha_quatro_estados_que_chamam_lambda_e_um_que_chama_glue():
    assert set(TASKS_LAMBDA) == {
        "IngerirTabela",
        "IngerirMoeda",
        "TransformarTabela",
        "TransformarPtax",
    }
    assert set(TASKS_GLUE) == {"ExecutarJobVendas"}
    assert set(TASKS) == set(TASKS_LAMBDA) | set(TASKS_GLUE)


@pytest.mark.parametrize("nome", sorted(TASKS_LAMBDA))
def test_estados_que_chamam_lambda_repetem_so_o_erro_transitorio(nome):
    estado = TASKS_LAMBDA[nome]
    assert len(estado["Retry"]) == 1
    regra = estado["Retry"][0]
    assert set(regra["ErrorEquals"]) == ERROS_REPETIDOS
    assert regra["MaxAttempts"] == 3
    assert regra["IntervalSeconds"] == 5
    assert regra["BackoffRate"] == 2


def test_erro_permanente_e_curingas_nao_estao_em_nenhum_retry():
    for estado in TODOS.values():
        for regra in estado.get("Retry", []):
            assert "ErroPermanente" not in regra["ErrorEquals"]
            assert "States.ALL" not in regra["ErrorEquals"]


def test_nenhum_catch_esconde_falha():
    assert "Catch" not in TEXTO


# Job de vendas


def test_map_de_vendas_tem_exatamente_as_tabelas_spark():
    assert sorted(_cargas()["tabelas_vendas"]) == sorted(TABELAS_SPARK)
    mapa = ESTADOS["TransformarVendas"]
    assert mapa["Type"] == "Map"
    assert mapa["ItemsPath"] == "$.tabelas_vendas"
    assert mapa["MaxConcurrency"] == 2
    assert mapa["ItemSelector"] == {"tabela.$": "$$.Map.Item.Value", "load_date.$": "$.load_date"}
    assert ESTADOS["TransformarPtax"]["Next"] == "TransformarVendas"


def test_estado_do_job_usa_a_integracao_sync_com_os_argumentos_do_job():
    estado = _task_do_map("TransformarVendas")
    assert estado["Resource"] == "arn:aws:states:::glue:startJobRun.sync"
    assert estado["TimeoutSeconds"] == 900
    assert estado["End"] is True
    assert estado["Parameters"] == {
        "JobName": "${glue_job_name}",
        "Arguments": {"--TABELA.$": "$.tabela", "--LOAD_DATE.$": "$.load_date"},
    }


def test_estado_do_job_repete_so_concorrencia_e_limite_de_chamadas():
    regras = _task_do_map("TransformarVendas")["Retry"]
    assert len(regras) == 1
    assert set(regras[0]["ErrorEquals"]) == {
        "Glue.ConcurrentRunsExceededException",
        "Glue.ThrottlingException",
    }
    assert regras[0]["MaxAttempts"] == 3
    assert regras[0]["IntervalSeconds"] == 30
    assert regras[0]["BackoffRate"] == 2


@pytest.mark.parametrize("nome", sorted(TASKS_GLUE))
def test_nenhum_estado_glue_repete_a_falha_do_job(nome):
    for regra in TASKS_GLUE[nome]["Retry"]:
        assert not {"States.TaskFailed", "States.ALL"} & set(regra["ErrorEquals"])


def test_cada_task_chama_a_funcao_certa():
    assert _task_do_map("IngerirTabelas")["Parameters"]["FunctionName"] == "${ingestao_arn}"
    assert _task_do_map("IngerirMoedas")["Parameters"]["FunctionName"] == "${ingestao_arn}"
    assert _task_do_map("TransformarTabelas")["Parameters"]["FunctionName"] == "${transformacao_arn}"
    assert ESTADOS["TransformarPtax"]["Parameters"]["FunctionName"] == "${transformacao_arn}"


def test_marcadores_do_templatefile_sao_exatamente_os_arns_passados():
    marcadores = set(re.findall(r"\$\{(.*?)\}", TEXTO))
    assert marcadores == {"ingestao_arn", "transformacao_arn", "glue_job_name"}
    assert "%{" not in TEXTO

    terraform = (TERRAFORM / "stepfunctions.tf").read_text(encoding="utf-8")
    for marcador in marcadores:
        assert re.search(rf"^\s*{marcador}\s*=", terraform, re.MULTILINE)
