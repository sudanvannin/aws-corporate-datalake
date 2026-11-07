"""Confere os contratos com o DDL e os arquivos reais do commit fixado. Rode com: pytest -m rede."""

import io
import json
import re
from datetime import date
from urllib.request import Request, urlopen

import boto3
import pyarrow.parquet as pq
import pytest
from moto import mock_aws

from datalake.contratos import COLUNAS_PTAX, CONTRATOS, TABELAS_SPARK
from datalake.fontes import COMMIT_ADVENTUREWORKS, chave_tabela, url_ptax, url_tabela
from datalake.transformacao import handler, parquet_em_bytes, transformar_ptax, transformar_tabela

pytestmark = pytest.mark.rede

RAW = "bucket-raw-de-teste"
SILVER = "bucket-silver-de-teste"
BANCO = "silver"
LOAD_DATE = date(2026, 11, 7)
URL_DDL = (
    "https://raw.githubusercontent.com/microsoft/sql-server-samples/"
    f"{COMMIT_ADVENTUREWORKS}/samples/databases/adventure-works/oltp-install-script/instawdb.sql"
)
TIPOS_DDL = {
    "int": "int",
    "smallint": "int",
    "tinyint": "int",
    "bit": "boolean",
    "Flag": "boolean",
    "NameStyle": "boolean",
    "money": "decimal(19,4)",
    "smallmoney": "decimal(10,4)",
    "datetime": "timestamp",
    "date": "date",
    "time": "string",
    "nvarchar": "string",
    "varchar": "string",
    "nchar": "string",
    "uniqueidentifier": "string",
    "hierarchyid": "string",
    "Name": "string",
    "AccountNumber": "string",
    "OrderNumber": "string",
}
_COLUNA_DDL = re.compile(r"\[(?P<nome>\w+)\]\s+(?P<resto>.*)")
_TIPO_DDL = re.compile(r"\[?(?P<tipo>\w+)\]?(?:\((?P<p>\d+)(?:,\s*(?P<s>\d+))?\))?")

todas = pytest.mark.parametrize("tabela", CONTRATOS.values(), ids=CONTRATOS.keys())


def baixar(url):
    pedido = Request(url, headers={"User-Agent": "datalake-testes/1.0"})
    with urlopen(pedido, timeout=60) as resposta:
        return resposta.read()


@pytest.fixture(scope="module")
def ddl():
    return baixar(URL_DDL).decode("utf-8-sig")


@pytest.fixture(scope="module")
def arquivos():
    return {nome: baixar(url_tabela(nome)) for nome in CONTRATOS}


def colunas_do_ddl(ddl, tabela):
    achado = re.search(
        rf"CREATE TABLE \[\w+\]\.\[{tabela}\]\((.*?)\n\) ON \[PRIMARY\]", ddl, re.DOTALL
    )
    assert achado, f"{tabela} não está no DDL"
    colunas = {}
    for bruta in achado[1].splitlines():
        coluna = _COLUNA_DDL.fullmatch(bruta.strip())
        if coluna:
            colunas[coluna["nome"]] = coluna["resto"]
    return colunas


def tipo_esperado(definicao):
    achado = _TIPO_DDL.match(definicao)
    tipo = achado["tipo"]
    if tipo in ("decimal", "numeric"):
        return f"decimal({achado['p']},{achado['s']})"
    return TIPOS_DDL[tipo]


def anulavel_esperado(definicao):
    if definicao.startswith("AS "):
        # ISNULL garante um resultado; o restante das calculadas pode ser nulo.
        return "ISNULL" not in definicao and "NOT NULL" not in definicao
    return "NOT NULL" not in definicao


@todas
def test_colunas_do_contrato_sao_as_do_ddl_na_mesma_ordem(ddl, tabela):
    assert [c.origem for c in tabela.colunas] == list(colunas_do_ddl(ddl, tabela.origem))


@todas
def test_tipos_e_nulabilidade_do_contrato_sao_os_do_ddl(ddl, tabela):
    definicoes = colunas_do_ddl(ddl, tabela.origem)
    for coluna in tabela.colunas:
        definicao = definicoes[coluna.origem]
        assert coluna.anulavel == anulavel_esperado(definicao), coluna.origem
        if not definicao.startswith("AS "):
            assert coluna.tipo == tipo_esperado(definicao), coluna.origem


@todas
def test_chave_do_contrato_e_a_chave_primaria_do_ddl(ddl, tabela):
    achado = re.search(
        rf"ALTER TABLE \[\w+\]\.\[{tabela.origem}\] WITH CHECK ADD\s+"
        r"CONSTRAINT \[PK_\w+\] PRIMARY KEY[^(]*\((.*?)\)",
        ddl,
        re.DOTALL,
    )
    assert achado, f"{tabela.origem} sem chave primária no DDL"
    nomes = {coluna.origem: coluna.nome for coluna in tabela.colunas}
    chave = tuple(nomes[parte] for parte in re.findall(r"\[(\w+)\]", achado[1]))
    assert tabela.chave == chave


def conferir_contagens_reais(tabela, corpo, resultado):
    primeira = resultado.rejeicoes[0] if resultado.rejeicoes else None
    assert primeira is None, f"{tabela.origem}, linha {primeira['linha']}: {primeira['motivo']}"
    assert corpo.endswith(b"\n")
    assert resultado.lidas == corpo.count(b"\n")
    assert len(resultado.linhas) == resultado.lidas


@todas
def test_arquivo_real_nao_tem_rejeicao_nem_duplicata(arquivos, tabela):
    corpo = arquivos[tabela.origem]

    resultado = transformar_tabela(corpo, tabela, LOAD_DATE)

    conferir_contagens_reais(tabela, corpo, resultado)
    if tabela.origem in TABELAS_SPARK:
        lido = pq.read_table(
            io.BytesIO(parquet_em_bytes(resultado.linhas, tabela.colunas_silver))
        )
        assert lido.num_rows == resultado.lidas
        assert "rowguid" not in lido.column_names


@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setenv("BUCKET_RAW", RAW)
    monkeypatch.setenv("BUCKET_SILVER", SILVER)
    monkeypatch.setenv("GLUE_DATABASE_SILVER", BANCO)
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket=RAW)
        s3.create_bucket(Bucket=SILVER)
        glue = boto3.client("glue", region_name="us-east-1")
        glue.create_database(DatabaseInput={"Name": BANCO})
        yield s3, glue


def test_tabelas_pequenas_reais_passam_pelo_handler(aws, arquivos):
    s3, glue = aws
    for tabela in CONTRATOS.values():
        if tabela.origem in TABELAS_SPARK:
            continue
        corpo = arquivos[tabela.origem]
        s3.put_object(Bucket=RAW, Key=chave_tabela(tabela.origem, LOAD_DATE), Body=corpo)

        retorno = handler(
            {"fonte": "adventureworks", "tabela": tabela.origem, "load_date": "2026-11-07"}, None
        )

        assert retorno["lidas"] == retorno["gravadas"] == corpo.count(b"\n"), tabela.origem
        assert retorno["rejeitadas"] == 0, tabela.origem
        objeto = s3.get_object(Bucket=SILVER, Key=retorno["key"])["Body"].read()
        lido = pq.read_table(io.BytesIO(objeto))
        assert lido.num_rows == retorno["lidas"]
        assert lido.column_names == [c.nome for c in tabela.colunas_silver]
        assert glue.get_table(DatabaseName=BANCO, Name=retorno["tabela_glue"])


def test_ptax_real_passa_sem_rejeicao():
    corpo = baixar(url_ptax("USD", date(2026, 10, 1), date(2026, 10, 2)))
    assert json.loads(corpo)["value"]
    key = "bcb/ptax/moeda=USD/load_date=2026-11-07/cotacoes_2026-10-01_2026-10-02.json"

    resultado = transformar_ptax([(key, corpo)])

    assert resultado.rejeicoes == []
    assert len(resultado.linhas) == resultado.lidas == len(json.loads(corpo)["value"])
    assert pq.read_table(io.BytesIO(parquet_em_bytes(resultado.linhas, COLUNAS_PTAX))).num_rows
