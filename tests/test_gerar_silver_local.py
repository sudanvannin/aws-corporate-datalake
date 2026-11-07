"""Testes da silver local, sem rede: `baixar` é sempre um dublê."""

import importlib.util
import socket
import tempfile
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from datalake.contratos import CONTRATOS
from datalake.fontes import url_ptax, url_tabela
from datalake.ingestao import ErroPermanente

RAIZ = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures"
CURRENCY = (FIXTURES / "Currency.csv").read_bytes()
EMPLOYEE = (FIXTURES / "Employee.csv").read_bytes()
PTAX = (FIXTURES / "ptax_usd.json").read_bytes()

_spec = importlib.util.spec_from_file_location(
    "gerar_silver_local", RAIZ / "scripts" / "gerar_silver_local.py"
)
modulo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(modulo)
gerar = modulo.gerar

TABELAS = [CONTRATOS["Currency"], CONTRATOS["Employee"]]


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    def recusar(*_args, **_kwargs):
        raise AssertionError("teste padrão tentou usar a rede")

    monkeypatch.setattr(socket.socket, "connect", recusar)


@pytest.fixture
def pasta():
    # O tmp_path do pytest depende de uma pasta fixa no Temp do usuário, que pode estar sem acesso.
    with tempfile.TemporaryDirectory() as caminho:
        yield Path(caminho)


class Baixador:
    def __init__(self, respostas=None):
        self.respostas = {
            url_tabela("Currency"): CURRENCY,
            url_tabela("Employee"): EMPLOYEE,
            url_ptax("USD", modulo.INICIO_PTAX, modulo.FIM_PTAX): PTAX,
            url_ptax("EUR", modulo.INICIO_PTAX, modulo.FIM_PTAX): PTAX,
            **(respostas or {}),
        }
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        resposta = self.respostas[url]
        if isinstance(resposta, Exception):
            raise resposta
        return resposta


def test_baixa_e_gera_a_silver_nos_caminhos_do_contrato(pasta):
    baixar = Baixador()

    linhas, baixados = gerar(pasta, baixar, TABELAS)

    assert baixados == 4
    assert sorted(linhas) == [
        "adventureworks_currency",
        "adventureworks_employee",
        "bcb_ptax_cotacao",
    ]
    assert sorted(p.name for p in (pasta / "data" / "raw").iterdir()) == [
        "Currency.csv",
        "Employee.csv",
        "ptax_EUR.json",
        "ptax_USD.json",
    ]
    for tabela_glue, total in linhas.items():
        lido = pq.read_table(pasta / "data" / "silver" / tabela_glue / "dados.parquet")
        assert lido.num_rows == total > 0
    lido = pq.read_table(pasta / "data" / "silver" / "bcb_ptax_cotacao" / "dados.parquet")
    assert set(lido.column("moeda").to_pylist()) == {"USD", "EUR"}
    assert "national_id_number" not in pq.read_schema(
        pasta / "data" / "silver" / "adventureworks_employee" / "dados.parquet"
    ).names


def test_ptax_usa_a_janela_fixa():
    assert modulo.INICIO_PTAX.isoformat() == "2022-01-01"
    assert modulo.FIM_PTAX.isoformat() == "2026-10-31"


def test_reaproveita_data_raw_sem_baixar_de_novo(pasta):
    gerar(pasta, Baixador(), TABELAS)
    parquet = pasta / "data" / "silver" / "adventureworks_currency" / "dados.parquet"
    primeira = parquet.read_bytes()
    baixar = Baixador()

    _, baixados = gerar(pasta, baixar, TABELAS)

    assert baixar.urls == []
    assert baixados == 0
    assert parquet.read_bytes() == primeira


def test_baixa_so_o_que_falta(pasta):
    raw = pasta / "data" / "raw"
    raw.mkdir(parents=True)
    (raw / "Currency.csv").write_bytes(CURRENCY)
    baixar = Baixador()

    _, baixados = gerar(pasta, baixar, TABELAS)

    assert baixados == 3
    assert url_tabela("Currency") not in baixar.urls


def test_falha_com_rejeicao_e_nao_grava_a_tabela(pasta):
    sujo = CURRENCY + b"colunas\ta\tmais\tdo que devia\n"

    rejeitadas = r"adventureworks_currency: 1 rejeitadas.*colunas_diferentes"
    with pytest.raises(ErroPermanente, match=rejeitadas):
        gerar(pasta, Baixador({url_tabela("Currency"): sujo}), TABELAS)

    assert not (pasta / "data" / "silver" / "adventureworks_currency").exists()


def test_falha_com_rejeicao_no_ptax(pasta):
    sem_campo = b'{"value": [{"cotacaoCompra": 5.1}]}'
    url = url_ptax("USD", modulo.INICIO_PTAX, modulo.FIM_PTAX)

    with pytest.raises(ErroPermanente, match="bcb_ptax_cotacao: 1 rejeitadas"):
        gerar(pasta, Baixador({url: sem_campo}), TABELAS)

    assert not (pasta / "data" / "silver" / "bcb_ptax_cotacao").exists()


def test_reexecucao_com_rejeicao_nao_esconde_o_erro_com_a_silver_anterior(pasta):
    gerar(pasta, Baixador(), TABELAS)
    (pasta / "data" / "raw" / "Currency.csv").write_bytes(b"linha ruim\n")

    with pytest.raises(ErroPermanente, match="adventureworks_currency"):
        gerar(pasta, Baixador(), TABELAS)


@pytest.mark.parametrize(
    ("resposta", "mensagem"),
    [
        (ErroPermanente("HTTP 404"), "HTTP 404"),
        (b"  \n", "corpo vazio"),
    ],
    ids=["erro_do_download", "corpo_vazio"],
)
def test_falha_no_download_nao_vira_cache(pasta, resposta, mensagem):
    with pytest.raises(ErroPermanente, match=mensagem):
        gerar(pasta, Baixador({url_tabela("Currency"): resposta}), TABELAS)

    assert not (pasta / "data" / "raw" / "Currency.csv").exists()
    assert not list((pasta / "data").rglob("*.parcial"))


def test_ptax_que_nao_e_json_nao_vira_cache(pasta):
    url = url_ptax("EUR", modulo.INICIO_PTAX, modulo.FIM_PTAX)

    with pytest.raises(ErroPermanente, match="não é JSON"):
        gerar(pasta, Baixador({url: b"<html>manutencao</html>"}), TABELAS)

    assert not (pasta / "data" / "raw" / "ptax_EUR.json").exists()


def test_tentativas_so_para_erro_transitorio(monkeypatch):
    chamadas = []

    def baixar(url):
        chamadas.append(url)
        if len(chamadas) < modulo.TENTATIVAS:
            raise modulo.ErroTransitorio("HTTP 503")
        return b"ok"

    monkeypatch.setattr(modulo, "_baixar", baixar)
    monkeypatch.setattr(modulo, "ESPERA_SEGUNDOS", 0)

    assert modulo.baixar_com_tentativas("u") == b"ok"
    assert len(chamadas) == modulo.TENTATIVAS

    monkeypatch.setattr(modulo, "_baixar", Baixador({"u": ErroPermanente("HTTP 404")}))
    with pytest.raises(ErroPermanente):
        modulo.baixar_com_tentativas("u")
