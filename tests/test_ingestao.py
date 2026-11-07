import hashlib
import io
import socket
from http.client import IncompleteRead, RemoteDisconnected
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

from datalake.ingestao import ErroPermanente, ErroTransitorio, handler

BUCKET = "bucket-raw-de-teste"
FIXTURES = Path(__file__).parent / "fixtures"
CSV_REAL = (FIXTURES / "Currency.csv").read_bytes()
PTAX_REAL = (FIXTURES / "ptax_usd.json").read_bytes()
PTAX_VAZIO = b'{"@odata.context":"https://exemplo/odata$metadata#x","value":[]}'

EVENTO_TABELA = {"fonte": "adventureworks", "tabela": "Currency", "load_date": "2026-11-07"}
EVENTO_PTAX = {"fonte": "bcb_ptax", "moeda": "USD", "load_date": "2026-11-07"}
EVENTO_BACKFILL = {**EVENTO_PTAX, "data_inicial": "2026-01-01", "data_final": "2026-03-31"}
CHAVE_TABELA = "adventureworks/financas/currency/load_date=2026-11-07/Currency.csv"
CHAVE_PTAX = "bcb/ptax/moeda=USD/load_date=2026-11-07/cotacoes_2026-10-08_2026-11-07.json"
URL_TABELA = (
    "https://raw.githubusercontent.com/microsoft/sql-server-samples/"
    "1346b94fab23bfa7edfdb32afae52282ddc3bfaa/"
    "samples/databases/adventure-works/oltp-install-script/Currency.csv"
)
BASE_PTAX = (
    "https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
    "CotacaoMoedaPeriodo(moeda=@moeda,dataInicial=@dataInicial,"
    "dataFinalCotacao=@dataFinalCotacao)"
)


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    """Falha o teste se alguma coisa tentar abrir uma conexão de verdade."""

    def recusar(*_args, **_kwargs):
        raise AssertionError("teste padrão tentou usar a rede")

    monkeypatch.setattr(socket.socket, "connect", recusar)


@pytest.fixture(scope="module")
def aws_simulada():
    """Um único mock_aws por módulo: cada início descarta a sessão do boto3, e recriá-la é caro."""
    with mock_aws():
        yield


@pytest.fixture
def s3(aws_simulada, monkeypatch):
    monkeypatch.setenv("BUCKET_RAW", BUCKET)
    cliente = boto3.client("s3", region_name="us-east-1")
    cliente.create_bucket(Bucket=BUCKET)
    yield cliente
    for chave in chaves(cliente):
        cliente.delete_object(Bucket=BUCKET, Key=chave)
    cliente.delete_bucket(Bucket=BUCKET)


def dublar_http(monkeypatch, corpo=b"", erro=None):
    """Substitui o urlopen: devolve o corpo a cada chamada, ou levanta o erro."""
    urlopen_falso = Mock(side_effect=erro or (lambda *_args, **_kwargs: io.BytesIO(corpo)))
    monkeypatch.setattr("datalake.ingestao.urlopen", urlopen_falso)
    return urlopen_falso


def url_pedida(urlopen_falso):
    return urlopen_falso.call_args.args[0].full_url


def chaves(s3):
    return [objeto["Key"] for objeto in s3.list_objects_v2(Bucket=BUCKET).get("Contents", [])]


def erro_http(codigo):
    return HTTPError("https://exemplo", codigo, "erro", None, io.BytesIO(b"pagina de erro"))


def sem(evento, campo):
    return {chave: valor for chave, valor in evento.items() if chave != campo}


# Carga com sucesso


def test_tabela_vai_para_o_caminho_do_contrato(s3, monkeypatch):
    dublar_http(monkeypatch, CSV_REAL)

    retorno = handler(EVENTO_TABELA, None)

    assert chaves(s3) == [CHAVE_TABELA]
    assert retorno == {
        "fonte": "adventureworks",
        "chave_origem": "Currency",
        "load_date": "2026-11-07",
        "bucket": BUCKET,
        "key": CHAVE_TABELA,
        "bytes": len(CSV_REAL),
        "sha256": hashlib.sha256(CSV_REAL).hexdigest(),
    }


def test_ptax_vai_para_o_caminho_do_contrato(s3, monkeypatch):
    dublar_http(monkeypatch, PTAX_REAL)

    retorno = handler(EVENTO_PTAX, None)

    assert chaves(s3) == [CHAVE_PTAX]
    assert retorno == {
        "fonte": "bcb_ptax",
        "chave_origem": "USD",
        "load_date": "2026-11-07",
        "bucket": BUCKET,
        "key": CHAVE_PTAX,
        "bytes": len(PTAX_REAL),
        "sha256": hashlib.sha256(PTAX_REAL).hexdigest(),
    }


def test_ptax_sem_datas_usa_os_30_dias_ate_load_date(s3, monkeypatch):
    urlopen_falso = dublar_http(monkeypatch, PTAX_REAL)

    handler({"fonte": "bcb_ptax", "moeda": "USD", "load_date": "2026-01-15"}, None)

    assert url_pedida(urlopen_falso) == (
        f"{BASE_PTAX}?@moeda='USD'&@dataInicial='12-16-2025'"
        "&@dataFinalCotacao='01-15-2026'&$format=json"
    )
    assert chaves(s3) == [
        "bcb/ptax/moeda=USD/load_date=2026-01-15/cotacoes_2025-12-16_2026-01-15.json"
    ]


def test_ptax_com_janela_explicita_grava_no_load_date(s3, monkeypatch):
    urlopen_falso = dublar_http(monkeypatch, PTAX_REAL)
    evento = {
        "fonte": "bcb_ptax",
        "moeda": "EUR",
        "load_date": "2026-11-07",
        "data_inicial": "2026-01-01",
        "data_final": "2026-03-31",
    }

    handler(evento, None)

    assert url_pedida(urlopen_falso) == (
        f"{BASE_PTAX}?@moeda='EUR'&@dataInicial='01-01-2026'"
        "&@dataFinalCotacao='03-31-2026'&$format=json"
    )
    assert chaves(s3) == [
        "bcb/ptax/moeda=EUR/load_date=2026-11-07/cotacoes_2026-01-01_2026-03-31.json"
    ]


def test_janela_de_um_dia_e_valida(s3, monkeypatch):
    dublar_http(monkeypatch, PTAX_REAL)

    handler({**EVENTO_PTAX, "data_inicial": "2026-10-01", "data_final": "2026-10-01"}, None)

    assert chaves(s3) == [
        "bcb/ptax/moeda=USD/load_date=2026-11-07/cotacoes_2026-10-01_2026-10-01.json"
    ]


def test_lista_vazia_do_ptax_e_valida(s3, monkeypatch):
    dublar_http(monkeypatch, PTAX_VAZIO)

    handler(EVENTO_PTAX, None)

    assert s3.get_object(Bucket=BUCKET, Key=CHAVE_PTAX)["Body"].read() == PTAX_VAZIO


def test_destino_vem_do_evento_e_nao_do_relogio(s3, monkeypatch):
    dublar_http(monkeypatch, CSV_REAL)

    handler({**EVENTO_TABELA, "load_date": "2001-02-03"}, None)

    assert chaves(s3) == ["adventureworks/financas/currency/load_date=2001-02-03/Currency.csv"]


def test_pedido_usa_timeout_de_30_segundos_e_user_agent_generico(s3, monkeypatch):
    urlopen_falso = dublar_http(monkeypatch, CSV_REAL)

    handler(EVENTO_TABELA, None)

    assert urlopen_falso.call_args.kwargs == {"timeout": 30}
    assert urlopen_falso.call_args.args[0].get_header("User-agent") == "datalake-ingestao/1.0"


# Bytes e sha256


@pytest.mark.parametrize(
    ("evento", "corpo"),
    [
        pytest.param(EVENTO_TABELA, CSV_REAL, id="csv-real"),
        pytest.param(EVENTO_PTAX, PTAX_REAL, id="ptax-real"),
        pytest.param(EVENTO_TABELA, b"\xef\xbb\xbfa\tb\r\nc\td\r\n", id="csv-com-bom-e-crlf"),
        pytest.param(EVENTO_TABELA, b"\xe9\xff\x00\t \n\n  ", id="csv-nao-utf8-com-espacos"),
        pytest.param(EVENTO_PTAX, b' {\r\n "value" : [ 1.50, 1.5 ] }\r\n ', id="ptax-com-espacos"),
    ],
)
def test_corpo_gravado_e_identico_ao_recebido(s3, monkeypatch, evento, corpo):
    dublar_http(monkeypatch, corpo)

    retorno = handler(evento, None)

    objeto = s3.get_object(Bucket=BUCKET, Key=retorno["key"])
    gravado = objeto["Body"].read()
    assert gravado == corpo
    assert retorno["bytes"] == len(corpo)
    assert retorno["sha256"] == hashlib.sha256(corpo).hexdigest()
    assert objeto["Metadata"]["sha256"] == hashlib.sha256(gravado).hexdigest()


@pytest.mark.parametrize(
    ("evento", "corpo", "url"),
    [
        pytest.param(EVENTO_TABELA, CSV_REAL, URL_TABELA, id="csv"),
        pytest.param(
            {**EVENTO_PTAX, "data_inicial": "2026-10-01", "data_final": "2026-10-02"},
            PTAX_REAL,
            f"{BASE_PTAX}?@moeda='USD'&@dataInicial='10-01-2026'"
            "&@dataFinalCotacao='10-02-2026'&$format=json",
            id="ptax",
        ),
    ],
)
def test_metadado_origem_url_e_a_url_pedida(s3, monkeypatch, evento, corpo, url):
    urlopen_falso = dublar_http(monkeypatch, corpo)

    retorno = handler(evento, None)

    assert url_pedida(urlopen_falso) == url
    metadados = s3.get_object(Bucket=BUCKET, Key=retorno["key"])["Metadata"]
    assert metadados["origem-url"] == url


# Reexecução


@pytest.mark.parametrize(
    ("evento", "corpo"),
    [
        pytest.param(EVENTO_TABELA, CSV_REAL, id="csv"),
        pytest.param(EVENTO_PTAX, PTAX_REAL, id="ptax"),
        pytest.param(EVENTO_BACKFILL, PTAX_REAL, id="ptax-backfill"),
    ],
)
def test_mesma_carga_duas_vezes_deixa_um_unico_objeto_com_os_mesmos_bytes(
    s3, monkeypatch, evento, corpo
):
    urlopen_falso = dublar_http(monkeypatch, corpo)

    primeira = handler(evento, None)
    segunda = handler(evento, None)

    assert urlopen_falso.call_count == 2
    assert primeira == segunda
    assert chaves(s3) == [primeira["key"]]
    assert s3.get_object(Bucket=BUCKET, Key=primeira["key"])["Body"].read() == corpo


def test_backfill_no_mesmo_load_date_nao_altera_a_carga_padrao(s3, monkeypatch):
    dublar_http(monkeypatch, PTAX_REAL)
    padrao = handler(EVENTO_PTAX, None)
    antes = s3.get_object(Bucket=BUCKET, Key=CHAVE_PTAX)

    dublar_http(monkeypatch, PTAX_VAZIO)
    backfill = handler(EVENTO_BACKFILL, None)

    chave_backfill = (
        "bcb/ptax/moeda=USD/load_date=2026-11-07/cotacoes_2026-01-01_2026-03-31.json"
    )
    assert backfill["key"] == chave_backfill
    assert sorted(chaves(s3)) == sorted([padrao["key"], chave_backfill])
    depois = s3.get_object(Bucket=BUCKET, Key=CHAVE_PTAX)
    assert depois["Body"].read() == PTAX_REAL
    assert depois["Metadata"] == antes["Metadata"]
    assert depois["ETag"] == antes["ETag"]
    assert depois["LastModified"] == antes["LastModified"]
    assert s3.get_object(Bucket=BUCKET, Key=chave_backfill)["Body"].read() == PTAX_VAZIO


def test_duas_janelas_explicitas_no_mesmo_load_date_deixam_dois_objetos(s3, monkeypatch):
    dublar_http(monkeypatch, PTAX_REAL)
    primeira = handler({**EVENTO_PTAX, "data_inicial": "2026-01-01", "data_final": "2026-01-31"}, None)

    dublar_http(monkeypatch, PTAX_VAZIO)
    segunda = handler({**EVENTO_PTAX, "data_inicial": "2026-02-01", "data_final": "2026-02-28"}, None)

    assert primeira["key"] != segunda["key"]
    assert sorted(chaves(s3)) == sorted([primeira["key"], segunda["key"]])
    assert s3.get_object(Bucket=BUCKET, Key=primeira["key"])["Body"].read() == PTAX_REAL
    assert s3.get_object(Bucket=BUCKET, Key=segunda["key"])["Body"].read() == PTAX_VAZIO


def test_falha_depois_de_uma_carga_boa_preserva_o_objeto_anterior(s3, monkeypatch):
    dublar_http(monkeypatch, CSV_REAL)
    handler(EVENTO_TABELA, None)

    dublar_http(monkeypatch, erro=erro_http(503))
    with pytest.raises(ErroTransitorio):
        handler(EVENTO_TABELA, None)

    assert s3.get_object(Bucket=BUCKET, Key=CHAVE_TABELA)["Body"].read() == CSV_REAL


# Erros de HTTP e de rede


@pytest.mark.parametrize("evento", [EVENTO_TABELA, EVENTO_PTAX], ids=["csv", "ptax"])
@pytest.mark.parametrize(
    ("codigo", "excecao"),
    [
        (429, ErroTransitorio),
        (500, ErroTransitorio),
        (503, ErroTransitorio),
        (599, ErroTransitorio),
        (400, ErroPermanente),
        (403, ErroPermanente),
        (404, ErroPermanente),
    ],
)
def test_http_classifica_o_erro_nao_repete_e_nao_grava(s3, monkeypatch, evento, codigo, excecao):
    urlopen_falso = dublar_http(monkeypatch, erro=erro_http(codigo))

    with pytest.raises(excecao):
        handler(evento, None)

    assert urlopen_falso.call_count == 1
    assert chaves(s3) == []


@pytest.mark.parametrize(
    "erro",
    [
        URLError("nome nao resolvido"),
        TimeoutError("timed out"),
        ConnectionResetError("reset"),
        RemoteDisconnected("fechou"),
    ],
    ids=lambda erro: type(erro).__name__,
)
def test_falha_de_rede_ao_conectar_e_transitoria(s3, monkeypatch, erro):
    urlopen_falso = dublar_http(monkeypatch, erro=erro)

    with pytest.raises(ErroTransitorio):
        handler(EVENTO_TABELA, None)

    assert urlopen_falso.call_count == 1
    assert chaves(s3) == []


@pytest.mark.parametrize(
    "erro",
    [TimeoutError("timed out"), ConnectionResetError("reset"), IncompleteRead(b"parte", 100)],
    ids=lambda erro: type(erro).__name__,
)
def test_falha_durante_a_leitura_do_corpo_e_transitoria(s3, monkeypatch, erro):
    class RespostaInterrompida(io.BytesIO):
        def read(self, *_args):
            raise erro

    dublar_http(monkeypatch, erro=lambda *_args, **_kwargs: RespostaInterrompida())

    with pytest.raises(ErroTransitorio):
        handler(EVENTO_TABELA, None)

    assert chaves(s3) == []


# Corpo inaceitável


@pytest.mark.parametrize("evento", [EVENTO_TABELA, EVENTO_PTAX], ids=["csv", "ptax"])
@pytest.mark.parametrize("corpo", [b"", b" \n\t\r\n"], ids=["vazio", "so-espacos"])
def test_corpo_vazio_e_permanente_e_nao_grava(s3, monkeypatch, evento, corpo):
    dublar_http(monkeypatch, corpo)

    with pytest.raises(ErroPermanente):
        handler(evento, None)

    assert chaves(s3) == []


@pytest.mark.parametrize(
    "corpo",
    [
        b"<html>manutencao</html>",
        b'{"value":[',
        b"\xff\xfe\x00",
        b"[]",
        b"null",
        b"{}",
        b'{"value":null}',
        b'{"value":{}}',
        b'{"value":"[]"}',
    ],
)
def test_ptax_sem_json_com_lista_value_e_permanente_e_nao_grava(s3, monkeypatch, corpo):
    dublar_http(monkeypatch, corpo)

    with pytest.raises(ErroPermanente):
        handler(EVENTO_PTAX, None)

    assert chaves(s3) == []


# Evento inválido

EVENTOS_INVALIDOS = {
    "nao-e-objeto": ["adventureworks"],
    "evento-nulo": None,
    "evento-vazio": {},
    "sem-fonte": sem(EVENTO_TABELA, "fonte"),
    "fonte-desconhecida": {**EVENTO_TABELA, "fonte": "sftp"},
    "fonte-nao-texto": {**EVENTO_TABELA, "fonte": ["adventureworks"]},
    "sem-tabela": sem(EVENTO_TABELA, "tabela"),
    "tabela-desconhecida": {**EVENTO_TABELA, "tabela": "Person"},
    "tabela-minuscula": {**EVENTO_TABELA, "tabela": "currency"},
    "tabela-com-caminho": {**EVENTO_TABELA, "tabela": "../../../outro-commit/Currency"},
    "tabela-com-query": {**EVENTO_TABELA, "tabela": "Currency.csv?x="},
    "tabela-com-quebra": {**EVENTO_TABELA, "tabela": "Currency\n"},
    "tabela-nao-texto": {**EVENTO_TABELA, "tabela": ["Currency"]},
    "tabela-numero": {**EVENTO_TABELA, "tabela": 1},
    "sem-moeda": sem(EVENTO_PTAX, "moeda"),
    "moeda-desconhecida": {**EVENTO_PTAX, "moeda": "BRL"},
    "moeda-minuscula": {**EVENTO_PTAX, "moeda": "usd"},
    "moeda-com-injecao": {**EVENTO_PTAX, "moeda": "USD'&$format=xml&x='"},
    "moeda-nao-texto": {**EVENTO_PTAX, "moeda": {"USD": 1}},
    "tabela-sem-load-date": sem(EVENTO_TABELA, "load_date"),
    "ptax-sem-load-date": sem(EVENTO_PTAX, "load_date"),
    "load-date-nulo": {**EVENTO_TABELA, "load_date": None},
    "load-date-numero": {**EVENTO_TABELA, "load_date": 20261107},
    "load-date-vazio": {**EVENTO_TABELA, "load_date": ""},
    "load-date-sem-separador": {**EVENTO_TABELA, "load_date": "20261107"},
    "load-date-semana-iso": {**EVENTO_TABELA, "load_date": "2026-W45-6"},
    "load-date-sem-zeros": {**EVENTO_TABELA, "load_date": "2026-1-1"},
    "load-date-mes-dia-ano": {**EVENTO_TABELA, "load_date": "11-07-2026"},
    "load-date-inexistente": {**EVENTO_TABELA, "load_date": "2026-02-30"},
    "load-date-com-hora": {**EVENTO_TABELA, "load_date": "2026-11-07T00:00:00"},
    "load-date-com-caminho": {**EVENTO_TABELA, "load_date": "2026-11-07/../x"},
    "load-date-com-quebra": {**EVENTO_TABELA, "load_date": "2026-11-07\n"},
    "load-date-sem-janela": {**EVENTO_PTAX, "load_date": "0001-01-01"},
    "so-data-inicial": {**EVENTO_PTAX, "data_inicial": "2026-01-01"},
    "so-data-final": {**EVENTO_PTAX, "data_final": "2026-01-01"},
    "janela-invertida": {**EVENTO_PTAX, "data_inicial": "2026-03-31", "data_final": "2026-01-01"},
    "data-inicial-nula": {**EVENTO_PTAX, "data_inicial": None, "data_final": "2026-01-01"},
    "datas-nulas": {**EVENTO_PTAX, "data_inicial": None, "data_final": None},
    "data-inicial-malformada": {
        **EVENTO_PTAX,
        "data_inicial": "01-01-2026",
        "data_final": "2026-01-02",
    },
    "data-final-com-injecao": {
        **EVENTO_PTAX,
        "data_inicial": "2026-01-01",
        "data_final": "2026-01-02'&x='",
    },
}


@pytest.mark.parametrize("evento", EVENTOS_INVALIDOS.values(), ids=EVENTOS_INVALIDOS.keys())
def test_evento_invalido_e_permanente_sem_requisicao_e_sem_gravar(s3, monkeypatch, evento):
    urlopen_falso = dublar_http(monkeypatch, CSV_REAL)

    with pytest.raises(ErroPermanente):
        handler(evento, None)

    urlopen_falso.assert_not_called()
    assert chaves(s3) == []


# O restante de cada evento é válido: o erro só pode vir do campo a mais.
EVENTOS_COM_CAMPO_DESCONHECIDO = {
    "tabela-com-moeda": {**EVENTO_TABELA, "moeda": "USD"},
    "tabela-com-moeda-nula": {**EVENTO_TABELA, "moeda": None},
    "tabela-com-data-inicial": {**EVENTO_TABELA, "data_inicial": "2026-01-01"},
    "tabela-com-data-final": {**EVENTO_TABELA, "data_final": "2026-01-01"},
    "tabela-com-janela": {**EVENTO_TABELA, "data_inicial": "2026-01-01", "data_final": "2026-01-02"},
    "tabela-com-campo-qualquer": {**EVENTO_TABELA, "x": 1},
    "ptax-com-tabela": {**EVENTO_PTAX, "tabela": "Currency"},
    "ptax-com-campo-qualquer": {**EVENTO_PTAX, "x": 1},
    "ptax-com-maiuscula": {**EVENTO_PTAX, "Load_Date": "2026-11-07"},
    "ptax-com-datas-com-erro-de-digitacao": {
        **EVENTO_PTAX,
        "data_incial": "2026-01-01",
        "data_fnal": "2026-03-31",
    },
    "ptax-com-janela-e-campo-a-mais": {**EVENTO_BACKFILL, "x": 1},
}


@pytest.mark.parametrize(
    "evento", EVENTOS_COM_CAMPO_DESCONHECIDO.values(), ids=EVENTOS_COM_CAMPO_DESCONHECIDO.keys()
)
def test_campo_desconhecido_ou_de_outra_fonte_e_invalido(s3, monkeypatch, evento):
    urlopen_falso = dublar_http(monkeypatch, CSV_REAL)

    with pytest.raises(ErroPermanente, match="campo desconhecido"):
        handler(evento, None)

    urlopen_falso.assert_not_called()
    assert chaves(s3) == []


# Configuração e S3


@pytest.mark.parametrize("valor", [None, ""], ids=["ausente", "vazia"])
def test_sem_bucket_raw_e_permanente_e_nao_baixa(monkeypatch, valor):
    if valor is None:
        monkeypatch.delenv("BUCKET_RAW", raising=False)
    else:
        monkeypatch.setenv("BUCKET_RAW", valor)
    urlopen_falso = dublar_http(monkeypatch, CSV_REAL)

    with pytest.raises(ErroPermanente):
        handler(EVENTO_TABELA, None)

    urlopen_falso.assert_not_called()


def test_erro_de_escrita_no_s3_nao_e_convertido(s3, monkeypatch):
    monkeypatch.setenv("BUCKET_RAW", "bucket-que-nao-existe")
    dublar_http(monkeypatch, CSV_REAL)

    with pytest.raises(ClientError) as erro:
        handler(EVENTO_TABELA, None)

    assert erro.value.response["Error"]["Code"] == "NoSuchBucket"
