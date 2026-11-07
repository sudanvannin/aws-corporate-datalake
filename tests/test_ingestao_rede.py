"""Baixa os dados reais da origem e grava no mock_aws. Rode com: pytest -m rede."""

import hashlib
import json

import boto3
import pytest
from moto import mock_aws

from datalake import ingestao
from datalake.fontes import TABELAS

pytestmark = pytest.mark.rede

BUCKET = "bucket-raw-de-teste"


@pytest.fixture
def s3(monkeypatch):
    monkeypatch.setenv("BUCKET_RAW", BUCKET)
    with mock_aws():
        cliente = boto3.client("s3", region_name="us-east-1")
        cliente.create_bucket(Bucket=BUCKET)
        yield cliente


def conferir_objeto(s3, retorno):
    objeto = s3.get_object(Bucket=BUCKET, Key=retorno["key"])
    corpo = objeto["Body"].read()
    assert retorno["bytes"] == len(corpo) > 0
    assert retorno["sha256"] == hashlib.sha256(corpo).hexdigest()
    assert objeto["Metadata"]["sha256"] == retorno["sha256"]
    return corpo


@pytest.mark.parametrize("tabela", sorted(TABELAS))
def test_tabela_real_chega_integra_e_retangular(s3, tabela):
    retorno = ingestao.handler(
        {"fonte": "adventureworks", "tabela": tabela, "load_date": "2026-11-07"}, None
    )

    corpo = conferir_objeto(s3, retorno)
    corpo.decode("utf-8")
    assert not corpo.startswith(b"\xef\xbb\xbf")
    # Divide só em LF: na origem nenhum campo contém quebra de linha, e bytes.splitlines
    # cortaria também em outros separadores.
    assert b"\r" not in corpo
    linhas = [linha for linha in corpo.split(b"\n") if linha]
    colunas = {linha.count(b"\t") + 1 for linha in linhas}
    assert len(colunas) == 1, f"{tabela} tem linhas com colunas diferentes: {colunas}"
    assert colunas.pop() > 1, f"{tabela} não está separada por tab"


def test_ptax_real_aceita_a_url_com_os_caracteres_literais(s3, monkeypatch):
    pedidos = []
    urlopen_real = ingestao.urlopen

    def espiar(pedido, **kwargs):
        pedidos.append(pedido)
        return urlopen_real(pedido, **kwargs)

    monkeypatch.setattr(ingestao, "urlopen", espiar)

    # A janela é passada e fixa, e contém dias úteis: value não pode vir vazia.
    retorno = ingestao.handler(
        {
            "fonte": "bcb_ptax",
            "moeda": "USD",
            "load_date": "2026-11-07",
            "data_inicial": "2026-10-01",
            "data_final": "2026-10-02",
        },
        None,
    )

    # O urllib não codifica ', @ e $: o caminho enviado ao servidor os leva como estão.
    assert pedidos[0].selector.endswith(
        "?@moeda='USD'&@dataInicial='10-01-2026'&@dataFinalCotacao='10-02-2026'&$format=json"
    )
    assert "%" not in pedidos[0].selector

    cotacoes = json.loads(conferir_objeto(s3, retorno))["value"]
    assert cotacoes
    assert {
        "paridadeCompra",
        "paridadeVenda",
        "cotacaoCompra",
        "cotacaoVenda",
        "dataHoraCotacao",
        "tipoBoletim",
    } == set(cotacoes[0])
    assert all(cotacao["dataHoraCotacao"].startswith("2026-10-0") for cotacao in cotacoes)


def test_ptax_real_com_janela_padrao(s3):
    retorno = ingestao.handler(
        {"fonte": "bcb_ptax", "moeda": "USD", "load_date": "2026-10-31"}, None
    )

    assert retorno["key"] == (
        "bcb/ptax/moeda=USD/load_date=2026-10-31/cotacoes_2026-10-01_2026-10-31.json"
    )
    assert json.loads(conferir_objeto(s3, retorno))["value"]
