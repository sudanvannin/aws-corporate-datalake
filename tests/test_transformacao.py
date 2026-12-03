import io
import json
import socket
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import boto3
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

from datalake.contratos import COLUNAS_PTAX, CONTRATOS
from datalake.fontes import chave_tabela
from datalake.ingestao import ErroPermanente
from datalake.transformacao import (
    handler,
    parquet_em_bytes,
    transformar_ptax,
    transformar_tabela,
)

RAW = "bucket-raw-de-teste"
SILVER = "bucket-silver-de-teste"
BANCO = "silver_de_teste"
FIXTURES = Path(__file__).parent / "fixtures"
CURRENCY_REAL = (FIXTURES / "Currency.csv").read_bytes()
EMPLOYEE_REAL = (FIXTURES / "Employee.csv").read_bytes()
PTAX_REAL = (FIXTURES / "ptax_usd.json").read_bytes()

LOAD_DATE = date(2026, 11, 7)
TS = "2019-04-30 00:00:00.000"
PARQUET_CURRENCY = "adventureworks/currency/dados.parquet"
QUARENTENA_CURRENCY = "_quarentena/adventureworks/currency/load_date=2026-11-07/rejeitadas.jsonl"
PARQUET_PTAX = "bcb/ptax_cotacao/dados.parquet"
QUARENTENA_PTAX = "_quarentena/bcb/ptax_cotacao/rejeitadas.jsonl"
CHAVE_PTAX = "bcb/ptax/moeda={moeda}/load_date={load_date}/cotacoes_{janela}.json"
EVENTO_PTAX = {"fonte": "bcb_ptax"}
SERDE = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
ENTRADA = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
SAIDA = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"


def evento(tabela="Currency", load_date="2026-11-07"):
    return {"fonte": "adventureworks", "tabela": tabela, "load_date": load_date}


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    def recusar(*_args, **_kwargs):
        raise AssertionError("teste padrão tentou usar a rede")

    monkeypatch.setattr(socket.socket, "connect", recusar)


@pytest.fixture(autouse=True)
def ambiente(monkeypatch):
    monkeypatch.setenv("BUCKET_RAW", RAW)
    monkeypatch.setenv("BUCKET_SILVER", SILVER)
    monkeypatch.setenv("GLUE_DATABASE_SILVER", BANCO)


@pytest.fixture(scope="module")
def aws_simulada():
    """Um único mock_aws por módulo: cada início descarta a sessão do boto3, e recriá-la é caro."""
    with mock_aws():
        yield


@pytest.fixture
def s3(aws_simulada):
    cliente = boto3.client("s3", region_name="us-east-1")
    for bucket in (RAW, SILVER):
        cliente.create_bucket(Bucket=bucket)
    yield cliente
    for bucket in (RAW, SILVER):
        for chave in chaves(cliente, bucket):
            cliente.delete_object(Bucket=bucket, Key=chave)
        cliente.delete_bucket(Bucket=bucket)


@pytest.fixture
def glue(aws_simulada):
    cliente = boto3.client("glue", region_name="us-east-1")
    cliente.create_database(DatabaseInput={"Name": BANCO})
    yield cliente
    cliente.delete_database(Name=BANCO)


@pytest.fixture
def aws(s3, glue):
    return s3, glue


def chaves(s3, bucket=SILVER):
    return [objeto["Key"] for objeto in s3.list_objects_v2(Bucket=bucket).get("Contents", [])]


def tabelas_glue(glue):
    return [tabela["Name"] for tabela in glue.get_tables(DatabaseName=BANCO)["TableList"]]


def carregar(s3, corpo, tabela="Currency", load_date=LOAD_DATE):
    s3.put_object(Bucket=RAW, Key=chave_tabela(tabela, load_date), Body=corpo)


def ler_parquet(s3, key):
    return pq.read_table(io.BytesIO(s3.get_object(Bucket=SILVER, Key=key)["Body"].read()))


def ler_quarentena(s3, key=QUARENTENA_CURRENCY):
    corpo = s3.get_object(Bucket=SILVER, Key=key)["Body"].read().decode("utf-8")
    return [json.loads(linha) for linha in corpo.splitlines()]


def moedas_validas(quantidade):
    """Linhas válidas de Currency com códigos diferentes."""
    return [f"C{i:02X}\tMoeda {i}\t{TS}" for i in range(quantidade)]


def bytes_de(linhas):
    return ("\n".join(linhas) + "\n").encode("utf-8")


def conferir_contagens(retorno, lidas, gravadas, rejeitadas):
    assert retorno["lidas"] == lidas
    assert retorno["gravadas"] == gravadas
    assert retorno["rejeitadas"] == rejeitadas
    assert retorno["lidas"] == retorno["gravadas"] + retorno["rejeitadas"]


# Leitura de volta do Parquet


def test_currency_real_le_de_volta_com_nomes_tipos_valores_e_data_de_carga(aws):
    s3, _ = aws
    carregar(s3, CURRENCY_REAL)

    retorno = handler(evento(), None)

    assert retorno == {
        "tabela_glue": "adventureworks_currency",
        "bucket": SILVER,
        "key": PARQUET_CURRENCY,
        "lidas": 105,
        "gravadas": 105,
        "rejeitadas": 0,
        "sobrepostas": 0,
    }
    lido = ler_parquet(s3, PARQUET_CURRENCY)
    assert lido.schema.names == ["currency_code", "name", "modified_date", "load_date"]
    assert lido.schema.types == [pa.string(), pa.string(), pa.timestamp("ms"), pa.date32()]
    assert lido.slice(0, 1).to_pylist() == [
        {
            "currency_code": "AED",
            "name": "Emirati Dirham",
            "modified_date": datetime(2019, 4, 30),
            "load_date": LOAD_DATE,
        }
    ]
    assert lido.num_rows == 105
    assert set(lido["load_date"].to_pylist()) == {LOAD_DATE}


def test_employee_real_le_de_volta_sem_as_colunas_excluidas(aws):
    s3, _ = aws
    carregar(s3, EMPLOYEE_REAL, "Employee")

    retorno = handler(evento("Employee"), None)

    conferir_contagens(retorno, 4, 4, 0)
    assert retorno["tabela_glue"] == "adventureworks_employee"
    lido = ler_parquet(s3, "adventureworks/employee/dados.parquet")
    assert {
        "national_id_number",
        "login_id",
        "birth_date",
        "marital_status",
        "rowguid",
    }.isdisjoint(lido.schema.names)
    assert dict(zip(lido.schema.names, lido.schema.types, strict=True)) == {
        "business_entity_id": pa.int32(),
        "organization_node": pa.string(),
        "organization_level": pa.int32(),
        "job_title": pa.string(),
        "gender": pa.string(),
        "hire_date": pa.date32(),
        "salaried_flag": pa.bool_(),
        "vacation_hours": pa.int32(),
        "sick_leave_hours": pa.int32(),
        "current_flag": pa.bool_(),
        "modified_date": pa.timestamp("ms"),
        "load_date": pa.date32(),
    }
    linhas = lido.to_pylist()
    assert linhas[0] == {
        "business_entity_id": 1,
        "organization_node": None,
        "organization_level": None,
        "job_title": "Chief Executive Officer",
        "gender": "M",
        "hire_date": date(2009, 1, 14),
        "salaried_flag": True,
        "vacation_hours": 99,
        "sick_leave_hours": 69,
        "current_flag": True,
        "modified_date": datetime(2014, 6, 30),
        "load_date": LOAD_DATE,
    }
    assert linhas[2]["organization_node"] == "5AC0"
    assert linhas[3]["salaried_flag"] is False
    # O dado sensível também não sobra em metadado nem em bytes do arquivo.
    objeto = s3.get_object(Bucket=SILVER, Key=retorno["key"])["Body"].read()
    assert b"295847284" not in objeto


def test_parquet_tem_snappy_timestamp_em_ms_e_decimal128(aws):
    s3, _ = aws
    linha = f"1\tEntrega\t.0000\t2024.9940\t{{GUID}}\t{TS}"
    carregar(s3, bytes_de([linha]), "ShipMethod")

    retorno = handler(evento("ShipMethod"), None)

    objeto = s3.get_object(Bucket=SILVER, Key=retorno["key"])["Body"].read()
    arquivo = pq.ParquetFile(io.BytesIO(objeto))
    grupo = arquivo.metadata.row_group(0)
    assert {grupo.column(i).compression for i in range(grupo.num_columns)} == {"SNAPPY"}
    schema = arquivo.schema_arrow
    assert schema.field("ship_base").type == pa.decimal128(19, 4)
    assert schema.field("modified_date").type == pa.timestamp("ms")
    assert not schema.field("ship_base").nullable
    assert arquivo.read().to_pylist()[0]["ship_base"] == Decimal("0.0000")
    assert arquivo.read().to_pylist()[0]["ship_rate"] == Decimal("2024.9940")


def test_line_total_com_escala_6_mantem_todas_as_casas():
    bruta = f"1	2		1	3	4	1.0000	.0000	2024.994000	GUID	{TS}"

    assert valor_de("SalesOrderDetail", bruta, "line_total") == Decimal("2024.994000")


def test_decimal_38_6_no_limite_nao_arredonda():
    valor = "99999999999999999999999999999999.999999"
    bruta = f"1	2		1	3	4	1.0000	.0000	{valor}	GUID	{TS}"

    assert str(valor_de("SalesOrderDetail", bruta, "line_total")) == valor


def test_decimal_38_6_no_limite_volta_igual_do_parquet():
    valor = "99999999999999999999999999999999.999999"
    bruta = f"1	2		1	3	4	1.0000	.0000	{valor}	GUID	{TS}"
    contrato = CONTRATOS["SalesOrderDetail"]
    resultado = transformar_tabela(bytes_de([bruta]), contrato, LOAD_DATE)

    lido = pq.read_table(io.BytesIO(parquet_em_bytes(resultado.linhas, contrato.colunas_silver)))

    assert lido.schema.field("line_total").type == pa.decimal128(38, 6)
    assert str(lido["line_total"][0].as_py()) == valor


# Regras de rejeição, de ponta a ponta

CASOS_DE_REJEICAO = {
    "colunas-a-mais": ("Currency", f"XXA\tMoeda\t{TS}\textra", "colunas_diferentes"),
    "colunas-a-menos": ("Currency", "XXA\tMoeda", "colunas_diferentes"),
    "linha-vazia-no-meio": ("Currency", "", "colunas_diferentes"),
    "inteiro-invalido": ("ScrapReason", f"abc\tMotivo\t{TS}", "valor_invalido:scrap_reason_id"),
    "inteiro-fora-do-int": (
        "ScrapReason",
        f"2147483648\tMotivo\t{TS}",
        "valor_invalido:scrap_reason_id",
    ),
    "decimal-escala-maior": (
        "ShipMethod",
        f"900\tEntrega\t1.00001\t1.0000\tGUID\t{TS}",
        "escala_maior:ship_base",
    ),
    "decimal-invalido": (
        "ShipMethod",
        f"900\tEntrega\tx\t1.0000\tGUID\t{TS}",
        "valor_invalido:ship_base",
    ),
    "data-invalida": (
        "EmployeeDepartmentHistory",
        f"900\t1\t1\t2026-02-30\t\t{TS}",
        "valor_invalido:start_date",
    ),
    "timestamp-invalido": (
        "Currency",
        "XXA\tMoeda\t2019-13-01 00:00:00.000",
        "valor_invalido:modified_date",
    ),
    "booleano-fora-de-0-e-1": (
        "Vendor",
        f"900\tCONTA\tNome\t1\t2\t1\t\t{TS}",
        "valor_invalido:preferred_vendor_status",
    ),
    "nulo-proibido": ("Currency", f"XXA\t\t{TS}", "nulo_proibido:name"),
    "so-espacos-em-nulo-proibido": ("Currency", f"XXA\t   \t{TS}", "nulo_proibido:name"),
    "nulo-em-coluna-excluida": (
        "ShipMethod",
        f"900\tEntrega\t1.0000\t1.0000\t\t{TS}",
        "nulo_proibido:rowguid",
    ),
}

def linhas_validas(tabela, quantidade):
    if tabela == "Currency":
        return moedas_validas(quantidade)
    modelos = {
        "ScrapReason": f"{{i}}\tMotivo\t{TS}",
        "ShipMethod": f"{{i}}\tEntrega\t1.0000\t1.0000\tGUID\t{TS}",
        "EmployeeDepartmentHistory": f"{{i}}\t1\t1\t2020-01-01\t\t{TS}",
        "Vendor": f"{{i}}\tCONTA\tNome\t1\t1\t1\t\t{TS}",
    }
    return [modelos[tabela].format(i=i) for i in range(1, quantidade + 1)]


@pytest.mark.parametrize(
    ("tabela", "ruim", "motivo"), CASOS_DE_REJEICAO.values(), ids=CASOS_DE_REJEICAO.keys()
)
def test_regra_de_rejeicao_no_handler(aws, tabela, ruim, motivo):
    s3, _ = aws
    # A linha ruim fica no meio do arquivo, para ter o número 51.
    linhas = linhas_validas(tabela, 99)
    linhas.insert(50, ruim)
    carregar(s3, bytes_de(linhas), tabela)

    retorno = handler(evento(tabela), None)

    conferir_contagens(retorno, 100, 99, 1)
    contrato = CONTRATOS[tabela]
    quarentena = (
        f"_quarentena/adventureworks/{contrato.nome}/load_date=2026-11-07/rejeitadas.jsonl"
    )
    assert ler_quarentena(s3, quarentena) == [{"linha": 51, "motivo": motivo, "conteudo": ruim}]
    assert ler_parquet(s3, retorno["key"]).num_rows == 99


def test_duplicata_fica_a_primeira_e_as_demais_vao_para_a_quarentena(aws):
    s3, _ = aws
    linhas = moedas_validas(198)
    primeira = f"AAA\tPrimeira\t{TS}"
    repetida = f"AAA\tSegunda\t{TS}"
    linhas[10] = primeira
    linhas[20] = repetida
    carregar(s3, bytes_de(linhas))

    retorno = handler(evento(), None)

    conferir_contagens(retorno, 198, 197, 1)
    assert ler_quarentena(s3) == [{"linha": 21, "motivo": "duplicata", "conteudo": repetida}]
    nomes = {
        linha["currency_code"]: linha["name"]
        for linha in ler_parquet(s3, PARQUET_CURRENCY).to_pylist()
    }
    assert nomes["AAA"] == "Primeira"


def test_linha_invalida_nao_conta_como_vista_para_duplicata():
    linhas = [f"AAA\t\t{TS}", f"AAA\tValida\t{TS}"]

    resultado = transformar_tabela(bytes_de(linhas), CONTRATOS["Currency"], LOAD_DATE)

    assert [r["motivo"] for r in resultado.rejeicoes] == ["nulo_proibido:name"]
    assert resultado.linhas[0][1] == "Valida"


def test_duplicata_compara_o_valor_convertido():
    tabela = CONTRATOS["ScrapReason"]
    linhas = [f"7\tA\t{TS}", f"07\tB\t{TS}"]

    resultado = transformar_tabela(bytes_de(linhas), tabela, LOAD_DATE)

    assert [r["motivo"] for r in resultado.rejeicoes] == ["duplicata"]


# Conversão, sem I/O


def valor_de(tabela, linha, coluna):
    contrato = CONTRATOS[tabela]
    resultado = transformar_tabela(bytes_de([linha]), contrato, LOAD_DATE)
    assert resultado.rejeicoes == []
    nomes = [c.nome for c in contrato.colunas_silver]
    return resultado.linhas[0][nomes.index(coluna)]


def motivo_de(tabela, linha):
    resultado = transformar_tabela(bytes_de([linha]), CONTRATOS[tabela], LOAD_DATE)
    assert len(resultado.rejeicoes) == 1
    assert resultado.linhas == []
    return resultado.rejeicoes[0]["motivo"]


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        (".0000", Decimal("0")),
        ("1", Decimal("1")),
        ("1.5", Decimal("1.5")),
        ("-1.2500", Decimal("-1.25")),
        ("  ", None),
    ],
)
def test_decimal_aceito(texto, esperado):
    linha = f"1\t2\t{texto}\t0\t.1000\t0\t0\tG\t{TS}"
    assert valor_de("SalesPerson", linha, "sales_quota") == esperado


@pytest.mark.parametrize("texto", ["1e5", "NaN", "Infinity", "1.", "1,5", "--1", "٣", "+1"])
def test_decimal_recusado(texto):
    assert motivo_de("ShipMethod", f"1\tE\t{texto}\t1\tG\t{TS}") == "valor_invalido:ship_base"


def test_decimal_acima_da_precisao_e_recusado():
    assert (
        motivo_de("ShipMethod", f"1\tE\t1000000000000000.0000\t1\tG\t{TS}")
        == "valor_invalido:ship_base"
    )
    assert valor_de(
        "ShipMethod", f"1\tE\t999999999999999.0000\t1\tG\t{TS}", "ship_base"
    ) == Decimal("999999999999999")


def test_escala_maior_com_zeros_a_direita_tambem_e_recusada():
    assert motivo_de("ShipMethod", f"1\tE\t1.00000\t1\tG\t{TS}") == "escala_maior:ship_base"


@pytest.mark.parametrize("texto", ["1.0", "+1", "1_000", "٣", "0x10", "-2147483649"])
def test_inteiro_recusado(texto):
    assert motivo_de("ScrapReason", f"{texto}\tM\t{TS}") == "valor_invalido:scrap_reason_id"


@pytest.mark.parametrize("texto", ["2147483647", "-2147483648", "007"])
def test_inteiro_aceito(texto):
    assert valor_de("ScrapReason", f"{texto}\tM\t{TS}", "scrap_reason_id") == int(texto)


@pytest.mark.parametrize("texto", ["2", "true", "True", "-1", "01"])
def test_booleano_recusado(texto):
    linha = f"1\tC\tN\t1\t{texto}\t1\t\t{TS}"
    assert motivo_de("Vendor", linha) == "valor_invalido:preferred_vendor_status"


@pytest.mark.parametrize(
    "texto",
    [
        "2019-04-30",
        "2019-04-30T00:00:00.000",
        "2019-04-30 00:00:00.0",
        "2019-04-30 00:00:00.0000",
        "2019-04-30 00:00:00.",
        "2019-02-30 00:00:00.000",
        "2019-04-30 24:00:00.000",
        "2019-4-30 00:00:00.000",
    ],
)
def test_timestamp_recusado(texto):
    assert motivo_de("Currency", f"XXA\tM\t{texto}") == "valor_invalido:modified_date"


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("2022-05-30 00:00:00.000", datetime(2022, 5, 30)),
        ("2022-05-30 13:14:15", datetime(2022, 5, 30, 13, 14, 15)),
        ("2022-05-30 13:14:15.123", datetime(2022, 5, 30, 13, 14, 15, 123000)),
    ],
)
def test_timestamp_aceito(texto, esperado):
    assert valor_de("Currency", f"XXA\tM\t{texto}", "modified_date") == esperado


@pytest.mark.parametrize("texto", ["20260107", "2026-1-7", "2026-02-30", "2026-01-07 00:00:00"])
def test_data_recusada(texto):
    linha = f"1\t1\t1\t{texto}\t\t{TS}"
    motivo = motivo_de("EmployeeDepartmentHistory", linha)
    assert motivo == "valor_invalido:start_date"


def test_nchar_perde_os_espacos_a_direita_e_vazio_vira_nulo():
    contrato = CONTRATOS["Product"]
    campos = [""] * len(contrato.colunas)
    valores = {
        "ProductID": "1",
        "Name": "Produto  ",
        "ProductNumber": " P-1",
        "MakeFlag": "0",
        "FinishedGoodsFlag": "1",
        "SafetyStockLevel": "1",
        "ReorderPoint": "1",
        "StandardCost": ".0000",
        "ListPrice": ".0000",
        "DaysToManufacture": "0",
        "ProductLine": "R ",
        "Class": "  ",
        "SellStartDate": TS,
        "rowguid": "G",
        "ModifiedDate": TS,
    }
    for i, coluna in enumerate(contrato.colunas):
        campos[i] = valores.get(coluna.origem, "")
    resultado = transformar_tabela(bytes_de(["\t".join(campos)]), contrato, LOAD_DATE)

    assert resultado.rejeicoes == []
    nomes = [c.nome for c in contrato.colunas_silver]
    linha = dict(zip(nomes, resultado.linhas[0], strict=True))
    assert linha["name"] == "Produto"
    assert linha["product_number"] == " P-1"  # Só os espaços à direita saem.
    assert linha["product_line"] == "R"
    assert linha["class"] is None
    assert linha["color"] is None


def test_espaco_a_direita_tambem_sai_de_outros_tipos():
    assert valor_de("ScrapReason", f"5 \tM\t{TS}", "scrap_reason_id") == 5


def test_linha_vazia_no_fim_e_ignorada_e_sem_fim_de_linha_tambem_vale():
    contrato = CONTRATOS["Currency"]
    com_lf = f"AAA\tM\t{TS}\n".encode()
    sem_lf = f"AAA\tM\t{TS}".encode()

    assert transformar_tabela(com_lf, contrato, LOAD_DATE).lidas == 1
    assert transformar_tabela(sem_lf, contrato, LOAD_DATE).lidas == 1
    assert transformar_tabela(b"", contrato, LOAD_DATE).lidas == 0


def test_segunda_linha_vazia_no_fim_e_lida_e_rejeitada():
    resultado = transformar_tabela(f"AAA\tM\t{TS}\n\n".encode(), CONTRATOS["Currency"], LOAD_DATE)

    assert resultado.lidas == 2
    assert [r["linha"] for r in resultado.rejeicoes] == [2]


def test_crlf_e_rejeitado_na_ultima_coluna():
    assert motivo_de("Currency", f"AAA\tM\t{TS}\r") == "valor_invalido:modified_date"


def test_so_lf_separa_linhas():
    corpo = f"AAA\tSepara dor\x85\x0b\x0c\t{TS}\n".encode()

    resultado = transformar_tabela(corpo, CONTRATOS["Currency"], LOAD_DATE)

    assert resultado.lidas == 1
    assert resultado.linhas[0][1] == "Separa dor\x85\x0b\x0c"


def test_utf8_invalido_rejeita_so_a_linha():
    corpo = b"AAA\tOk\t" + TS.encode() + b"\nBBB\t\xe9\t" + TS.encode() + b"\n"

    resultado = transformar_tabela(corpo, CONTRATOS["Currency"], LOAD_DATE)

    assert resultado.lidas == 2
    assert len(resultado.linhas) == 1
    assert resultado.rejeicoes == [
        {"linha": 2, "motivo": "utf8_invalido", "conteudo": f"BBB\t\\xe9\t{TS}"}
    ]


# Limite


def test_acima_de_1_por_cento_nao_toca_na_silver_nem_no_catalogo(aws):
    s3, glue = aws
    carregar(s3, CURRENCY_REAL)
    handler(evento(), None)
    objeto_antes = s3.get_object(Bucket=SILVER, Key=PARQUET_CURRENCY)
    catalogo_antes = glue.get_table(DatabaseName=BANCO, Name="adventureworks_currency")["Table"]

    linhas = moedas_validas(98)
    ruim = "uma linha ruim"
    carregar(s3, bytes_de([ruim, *linhas]))
    with pytest.raises(ErroPermanente, match="1 rejeitadas em 99 lidas"):
        handler(evento(), None)

    assert ler_quarentena(s3) == [
        {"linha": 1, "motivo": "colunas_diferentes", "conteudo": ruim}
    ]
    objeto_depois = s3.get_object(Bucket=SILVER, Key=PARQUET_CURRENCY)
    assert objeto_depois["ETag"] == objeto_antes["ETag"]
    assert objeto_depois["LastModified"] == objeto_antes["LastModified"]
    assert ler_parquet(s3, PARQUET_CURRENCY).num_rows == 105
    catalogo_depois = glue.get_table(DatabaseName=BANCO, Name="adventureworks_currency")["Table"]
    assert catalogo_depois == catalogo_antes


def test_acima_do_limite_sem_silver_anterior_nao_cria_parquet_nem_tabela(aws):
    s3, glue = aws
    carregar(s3, bytes_de(["ruim", *moedas_validas(98)]))

    with pytest.raises(ErroPermanente):
        handler(evento(), None)

    assert chaves(s3) == [QUARENTENA_CURRENCY]
    assert tabelas_glue(glue) == []


def test_exatamente_1_por_cento_passa(aws):
    s3, glue = aws
    carregar(s3, bytes_de(["ruim", *moedas_validas(99)]))

    retorno = handler(evento(), None)

    conferir_contagens(retorno, 100, 99, 1)
    assert sorted(chaves(s3)) == sorted([PARQUET_CURRENCY, QUARENTENA_CURRENCY])
    assert tabelas_glue(glue) == ["adventureworks_currency"]


@pytest.mark.parametrize("corpo", [b"", b"\n"], ids=["sem-bytes", "uma-linha-vazia-rejeitada"])
def test_arquivo_sem_linhas_validas_e_permanente(aws, corpo):
    s3, glue = aws
    carregar(s3, corpo)

    with pytest.raises(ErroPermanente):
        handler(evento(), None)

    assert PARQUET_CURRENCY not in chaves(s3)
    assert tabelas_glue(glue) == []


def test_arquivo_vazio_apaga_a_quarentena_anterior_e_nao_cria_outra(aws):
    s3, _ = aws
    s3.put_object(Bucket=SILVER, Key=QUARENTENA_CURRENCY, Body=b"antiga")
    carregar(s3, b"")

    with pytest.raises(ErroPermanente, match="0 rejeitadas em 0 lidas"):
        handler(evento(), None)

    assert chaves(s3) == []


# Reexecução


def test_reexecucao_da_as_mesmas_linhas_um_parquet_e_uma_tabela(aws):
    s3, glue = aws
    carregar(s3, CURRENCY_REAL)

    primeira = handler(evento(), None)
    linhas = ler_parquet(s3, PARQUET_CURRENCY).to_pylist()
    segunda = handler(evento(), None)

    assert primeira == segunda
    assert chaves(s3) == [PARQUET_CURRENCY]
    assert ler_parquet(s3, PARQUET_CURRENCY).to_pylist() == linhas
    assert tabelas_glue(glue) == ["adventureworks_currency"]


def test_reexecucao_sem_rejeicoes_apaga_a_quarentena_anterior(aws):
    s3, _ = aws
    carregar(s3, bytes_de(["ruim", *moedas_validas(99)]))
    handler(evento(), None)
    assert QUARENTENA_CURRENCY in chaves(s3)

    carregar(s3, bytes_de(moedas_validas(100)))
    handler(evento(), None)

    assert chaves(s3) == [PARQUET_CURRENCY]


def test_quarentena_de_outra_data_de_carga_nao_e_apagada(aws):
    s3, _ = aws
    outra = "_quarentena/adventureworks/currency/load_date=2026-11-06/rejeitadas.jsonl"
    s3.put_object(Bucket=SILVER, Key=outra, Body=b"antiga")
    carregar(s3, CURRENCY_REAL)

    handler(evento(), None)

    assert outra in chaves(s3)


def test_outra_carga_troca_a_silver_inteira(aws):
    s3, _ = aws
    carregar(s3, CURRENCY_REAL)
    handler(evento(), None)

    amanha = date(2026, 11, 8)
    carregar(s3, bytes_de(moedas_validas(2)), load_date=amanha)
    handler(evento(load_date="2026-11-08"), None)

    lido = ler_parquet(s3, PARQUET_CURRENCY)
    assert lido.num_rows == 2
    assert set(lido["load_date"].to_pylist()) == {amanha}


# PTAX


def corpo_ptax(*registros):
    return ('{"@odata.context":"x","value":[' + ",".join(registros) + "]}").encode("utf-8")


def cotacao(
    data_hora="2026-10-01 10:10:11.547731",
    tipo="Abertura",
    compra="5.18570",
    venda="5.18630",
):
    return (
        f'{{"paridadeCompra":1.00000,"paridadeVenda":1.00000,"cotacaoCompra":{compra},'
        f'"cotacaoVenda":{venda},"dataHoraCotacao":"{data_hora}","tipoBoletim":"{tipo}"}}'
    )


def chave_ptax(moeda="USD", load_date="2026-11-07", janela="2026-10-01_2026-10-02"):
    return CHAVE_PTAX.format(moeda=moeda, load_date=load_date, janela=janela)


def gravar_ptax(s3, objetos):
    for chave, corpo in objetos.items():
        s3.put_object(Bucket=RAW, Key=chave, Body=corpo)


def test_ptax_real_le_de_volta_com_nomes_tipos_e_valores_exatos(aws):
    s3, glue = aws
    chave = chave_ptax()
    gravar_ptax(s3, {chave: PTAX_REAL})

    retorno = handler(EVENTO_PTAX, None)

    assert retorno == {
        "tabela_glue": "bcb_ptax_cotacao",
        "bucket": SILVER,
        "key": PARQUET_PTAX,
        "lidas": 10,
        "gravadas": 10,
        "rejeitadas": 0,
        "sobrepostas": 0,
    }
    lido = ler_parquet(s3, PARQUET_PTAX)
    assert lido.schema.names == [coluna.nome for coluna in COLUNAS_PTAX]
    assert lido.schema.types == [
        pa.string(),
        pa.timestamp("ms"),
        pa.date32(),
        pa.string(),
        pa.decimal128(13, 5),
        pa.decimal128(13, 5),
        pa.decimal128(13, 5),
        pa.decimal128(13, 5),
        pa.date32(),
    ]
    assert lido.to_pylist()[0] == {
        "moeda": "USD",
        "data_hora_cotacao": datetime(2026, 10, 1, 10, 10, 11, 547000),
        "data_cotacao": date(2026, 10, 1),
        "tipo_boletim": "Abertura",
        "cotacao_compra": Decimal("5.18570"),
        "cotacao_venda": Decimal("5.18630"),
        "paridade_compra": Decimal("1.00000"),
        "paridade_venda": Decimal("1.00000"),
        "load_date": LOAD_DATE,
    }
    assert tabelas_glue(glue) == ["bcb_ptax_cotacao"]


def test_janelas_sobrepostas_nao_duplicam_e_fica_a_maior_data_de_carga(aws):
    s3, _ = aws
    # A ordem das chaves no S3 é contrária à do load_date dentro da mesma moeda.
    antiga = chave_ptax(load_date="2026-10-01", janela="zzzz")
    nova = chave_ptax(load_date="2026-11-07", janela="aaaa")
    gravar_ptax(
        s3,
        {
            antiga: corpo_ptax(cotacao(compra="1.11111"), cotacao("2026-10-02 10:00:00.5")),
            nova: corpo_ptax(cotacao(compra="2.22222")),
        },
    )

    retorno = handler(EVENTO_PTAX, None)

    assert retorno["lidas"] == 3
    assert retorno["gravadas"] == 2
    assert retorno["rejeitadas"] == 0
    assert retorno["sobrepostas"] == 1
    assert retorno["lidas"] == retorno["gravadas"] + retorno["rejeitadas"] + retorno["sobrepostas"]
    assert QUARENTENA_PTAX not in chaves(s3)
    linhas = ler_parquet(s3, PARQUET_PTAX).to_pylist()
    assert linhas[0]["cotacao_compra"] == Decimal("2.22222")
    assert linhas[0]["load_date"] == date(2026, 11, 7)
    assert linhas[1]["load_date"] == date(2026, 10, 1)


def test_empate_de_data_de_carga_fica_a_maior_chave_no_s3():
    menor = chave_ptax(janela="2026-01-01_2026-01-31")
    maior = chave_ptax(janela="2026-02-01_2026-02-28")

    objeto_menor = (menor, corpo_ptax(cotacao(compra="1.00000")))
    objeto_maior = (maior, corpo_ptax(cotacao(compra="2.00000")))

    for objetos in ([objeto_menor, objeto_maior], [objeto_maior, objeto_menor]):
        resultado = transformar_ptax(objetos)
        assert resultado.sobrepostas == 1
        assert [linha[4] for linha in resultado.linhas] == [Decimal("2.00000")]


def test_moedas_diferentes_nao_se_misturam():
    resultado = transformar_ptax(
        [
            (chave_ptax("USD"), corpo_ptax(cotacao(compra="5.00000"))),
            (chave_ptax("EUR"), corpo_ptax(cotacao(compra="6.00000"))),
        ]
    )

    assert resultado.sobrepostas == 0
    assert [(linha[0], linha[4]) for linha in resultado.linhas] == [
        ("EUR", Decimal("6.00000")),
        ("USD", Decimal("5.00000")),
    ]


def test_ptax_ordena_por_moeda_data_hora_e_boletim():
    registros = [
        cotacao("2026-10-01 13:00:00.5", "Fechamento"),
        cotacao("2026-10-01 13:00:00.47", "Abertura"),
        cotacao("2026-10-01 13:00:00.5", "Abertura"),
    ]

    resultado = transformar_ptax([(chave_ptax(), corpo_ptax(*registros))])

    assert [(linha[1].microsecond, linha[3]) for linha in resultado.linhas] == [
        (470000, "Abertura"),
        (500000, "Abertura"),
        (500000, "Fechamento"),
    ]


def test_chave_do_ptax_compara_o_texto_original_da_data_e_hora():
    # Os dois caem no mesmo milissegundo, mas o texto de origem é diferente.
    registros = [
        cotacao("2026-10-01 10:00:00.123456"),
        cotacao("2026-10-01 10:00:00.123999"),
    ]

    resultado = transformar_ptax([(chave_ptax(), corpo_ptax(*registros))])

    assert resultado.rejeicoes == []
    assert [linha[1].microsecond for linha in resultado.linhas] == [123000, 123000]


def test_duplicata_dentro_do_mesmo_objeto_vai_para_a_quarentena():
    chave = chave_ptax()
    repetida = cotacao(compra="9.00000")

    resultado = transformar_ptax([(chave, corpo_ptax(cotacao(), repetida))])

    assert resultado.lidas == 2
    assert resultado.sobrepostas == 0
    assert resultado.linhas[0][4] == Decimal("5.18570")
    assert [(r["linha"], r["motivo"]) for r in resultado.rejeicoes] == [(chave, "duplicata")]
    assert '"cotacaoCompra":9.00000' in resultado.rejeicoes[0]["conteudo"]


@pytest.mark.parametrize(
    ("registro", "motivo"),
    [
        ('"texto"', "registro_invalido"),
        ("null", "registro_invalido"),
        ('{"tipoBoletim":"Abertura"}', "campos_diferentes"),
        (cotacao()[:-1] + ',"novo":1}', "campos_diferentes"),
        (cotacao(compra="null"), "nulo_proibido:cotacao_compra"),
        (cotacao(compra='"5.18570"'), "valor_invalido:cotacao_compra"),
        (cotacao(compra="true"), "valor_invalido:cotacao_compra"),
        (cotacao(compra="NaN"), "valor_invalido:cotacao_compra"),
        (cotacao(compra="1.123456"), "escala_maior:cotacao_compra"),
        (cotacao(compra="123456789.00000"), "valor_invalido:cotacao_compra"),
        (cotacao(venda="1.123456"), "escala_maior:cotacao_venda"),
        (cotacao("2026-10-01"), "valor_invalido:data_hora_cotacao"),
        (cotacao("2026-02-30 10:00:00.1"), "valor_invalido:data_hora_cotacao"),
        (cotacao("2026-10-01 10:00:00.1234567"), "valor_invalido:data_hora_cotacao"),
        (cotacao(tipo=""), "nulo_proibido:tipo_boletim"),
    ],
)
def test_registro_ptax_invalido_vai_para_a_quarentena(registro, motivo):
    chave = chave_ptax()

    resultado = transformar_ptax([(chave, corpo_ptax(cotacao("2026-10-03 10:00:00"), registro))])

    assert resultado.lidas == 2
    assert len(resultado.linhas) == 1
    assert [(r["linha"], r["motivo"]) for r in resultado.rejeicoes] == [(chave, motivo)]


def test_conteudo_da_quarentena_mantem_o_numero_como_veio():
    registro = cotacao(compra="1.123456")

    resultado = transformar_ptax([(chave_ptax(), corpo_ptax(registro))])

    assert resultado.rejeicoes[0]["conteudo"] == registro


@pytest.mark.parametrize(
    ("chave", "corpo", "motivo"),
    [
        (chave_ptax(), b"<html>", "json_invalido"),
        (chave_ptax(), b"\xff\xfe\x00", "json_invalido"),
        (chave_ptax(), b"[]", "json_invalido"),
        (chave_ptax(), b'{"value":null}', "json_invalido"),
        ("bcb/ptax/solto.json", corpo_ptax(cotacao()), "caminho_invalido"),
        (chave_ptax(moeda="BRL"), corpo_ptax(cotacao()), "caminho_invalido"),
        (chave_ptax(load_date="2026-02-30"), corpo_ptax(cotacao()), "caminho_invalido"),
    ],
)
def test_objeto_ptax_inaproveitavel_conta_uma_linha_rejeitada(chave, corpo, motivo):
    resultado = transformar_ptax([(chave, corpo)])

    assert resultado.lidas == 1
    assert resultado.linhas == []
    assert [(r["linha"], r["motivo"]) for r in resultado.rejeicoes] == [(chave, motivo)]


def test_sobrepostas_nao_contam_para_o_limite(aws):
    s3, _ = aws
    registros = [cotacao(f"2026-10-01 10:00:{i:02d}") for i in range(10)]
    gravar_ptax(
        s3,
        {
            chave_ptax(load_date="2026-11-06"): corpo_ptax(*registros),
            chave_ptax(load_date="2026-11-07"): corpo_ptax(*registros),
        },
    )

    retorno = handler(EVENTO_PTAX, None)

    assert retorno["sobrepostas"] == 10
    assert retorno["gravadas"] == 10
    assert retorno["rejeitadas"] == 0


def test_ptax_acima_do_limite_grava_quarentena_e_para(aws):
    s3, glue = aws
    chave = chave_ptax()
    gravar_ptax(s3, {chave: corpo_ptax(cotacao(), cotacao(compra="null", tipo="Fechamento"))})

    with pytest.raises(ErroPermanente):
        handler(EVENTO_PTAX, None)

    assert chaves(s3) == [QUARENTENA_PTAX]
    assert ler_quarentena(s3, QUARENTENA_PTAX)[0]["linha"] == chave
    assert tabelas_glue(glue) == []


def test_ptax_com_listas_vazias_nao_tem_linhas_e_e_permanente(aws):
    s3, glue = aws
    s3.put_object(Bucket=SILVER, Key=QUARENTENA_PTAX, Body=b"antiga")
    gravar_ptax(s3, {chave_ptax(): corpo_ptax()})

    with pytest.raises(ErroPermanente, match="0 rejeitadas em 0 lidas"):
        handler(EVENTO_PTAX, None)

    assert chaves(s3) == []
    assert tabelas_glue(glue) == []


def test_ptax_reexecucao_apaga_a_quarentena_e_mantem_um_parquet(aws):
    s3, glue = aws
    s3.put_object(Bucket=SILVER, Key=QUARENTENA_PTAX, Body=b"antiga")
    gravar_ptax(s3, {chave_ptax(): PTAX_REAL})

    primeira = handler(EVENTO_PTAX, None)
    segunda = handler(EVENTO_PTAX, None)

    assert primeira == segunda
    assert chaves(s3) == [PARQUET_PTAX]
    assert tabelas_glue(glue) == ["bcb_ptax_cotacao"]


# Catálogo


def test_catalogo_cria_a_tabela_com_location_tipos_serde_e_parametros(aws):
    s3, glue = aws
    carregar(s3, CURRENCY_REAL)

    handler(evento(), None)

    tabela = glue.get_table(DatabaseName=BANCO, Name="adventureworks_currency")["Table"]
    assert tabela["TableType"] == "EXTERNAL_TABLE"
    assert tabela["Parameters"]["classification"] == "parquet"
    assert tabela.get("PartitionKeys", []) == []
    descritor = tabela["StorageDescriptor"]
    assert descritor["Location"] == f"s3://{SILVER}/adventureworks/currency/"
    assert descritor["InputFormat"] == ENTRADA
    assert descritor["OutputFormat"] == SAIDA
    assert descritor["SerdeInfo"]["SerializationLibrary"] == SERDE
    assert [(c["Name"], c["Type"]) for c in descritor["Columns"]] == [
        ("currency_code", "string"),
        ("name", "string"),
        ("modified_date", "timestamp"),
        ("load_date", "date"),
    ]


def test_catalogo_usa_os_tipos_do_contrato_e_a_pasta_do_ptax(aws):
    s3, glue = aws
    gravar_ptax(s3, {chave_ptax(): PTAX_REAL})

    handler(EVENTO_PTAX, None)

    descritor = glue.get_table(DatabaseName=BANCO, Name="bcb_ptax_cotacao")["Table"][
        "StorageDescriptor"
    ]
    assert descritor["Location"] == f"s3://{SILVER}/bcb/ptax_cotacao/"
    assert [(c["Name"], c["Type"]) for c in descritor["Columns"]] == [
        (coluna.nome, coluna.tipo) for coluna in COLUNAS_PTAX
    ]


def test_catalogo_e_atualizado_na_segunda_execucao(aws):
    s3, glue = aws
    carregar(s3, CURRENCY_REAL)
    handler(evento(), None)
    # Simula uma definição antiga: a segunda execução precisa trocar pela do contrato.
    glue.update_table(
        DatabaseName=BANCO,
        TableInput={
            "Name": "adventureworks_currency",
            "TableType": "EXTERNAL_TABLE",
            "StorageDescriptor": {
                "Columns": [{"Name": "antiga", "Type": "string"}],
                "Location": "s3://outro/",
            },
        },
    )

    handler(evento(), None)

    assert tabelas_glue(glue) == ["adventureworks_currency"]
    tabela = glue.get_table(DatabaseName=BANCO, Name="adventureworks_currency")["Table"]
    assert [c["Name"] for c in tabela["StorageDescriptor"]["Columns"]][0] == "currency_code"
    assert tabela["StorageDescriptor"]["Location"].endswith("/adventureworks/currency/")
    assert tabela["Parameters"]["classification"] == "parquet"


# Ordem


def test_falha_no_catalogo_aparece_e_o_parquet_ja_e_o_da_entrada_atual(aws, monkeypatch):
    s3, glue = aws
    carregar(s3, CURRENCY_REAL)
    handler(evento(), None)
    carregar(s3, bytes_de(moedas_validas(3)))
    monkeypatch.setenv("GLUE_DATABASE_SILVER", "banco-que-nao-existe")

    with pytest.raises(ClientError) as erro:
        handler(evento(), None)

    assert erro.value.response["Error"]["Code"] == "EntityNotFoundException"
    assert ler_parquet(s3, PARQUET_CURRENCY).num_rows == 3


def dublar_clientes(monkeypatch, s3_real, glue_falso):
    s3_falho = Mock(wraps=s3_real)

    def put_object(**kwargs):
        if kwargs["Key"].endswith(".parquet"):
            raise ClientError({"Error": {"Code": "SlowDown", "Message": "falha"}}, "PutObject")
        return s3_real.put_object(**kwargs)

    s3_falho.put_object.side_effect = put_object
    clientes = {"s3": s3_falho, "glue": glue_falso}
    monkeypatch.setattr("datalake.transformacao.boto3.client", lambda nome: clientes[nome])


def test_falha_no_put_do_parquet_nao_chama_o_catalogo(s3, monkeypatch):
    carregar(s3, CURRENCY_REAL)
    glue_falso = Mock()
    dublar_clientes(monkeypatch, s3, glue_falso)

    with pytest.raises(ClientError) as erro:
        handler(evento(), None)

    assert erro.value.response["Error"]["Code"] == "SlowDown"
    glue_falso.create_table.assert_not_called()
    glue_falso.update_table.assert_not_called()


def test_quarentena_e_gravada_antes_do_parquet(s3, monkeypatch):
    carregar(s3, bytes_de(["ruim", *moedas_validas(99)]))
    dublar_clientes(monkeypatch, s3, Mock())

    with pytest.raises(ClientError):
        handler(evento(), None)

    assert chaves(s3) == [QUARENTENA_CURRENCY]


def test_erro_do_catalogo_que_nao_e_conflito_nao_tenta_atualizar(s3, monkeypatch):
    carregar(s3, CURRENCY_REAL)
    glue_falso = Mock()
    glue_falso.create_table.side_effect = ClientError(
        {"Error": {"Code": "AccessDeniedException", "Message": "negado"}}, "CreateTable"
    )
    monkeypatch.setattr(
        "datalake.transformacao.boto3.client",
        lambda nome: {"s3": s3, "glue": glue_falso}[nome],
    )

    with pytest.raises(ClientError) as erro:
        handler(evento(), None)

    assert erro.value.response["Error"]["Code"] == "AccessDeniedException"
    glue_falso.update_table.assert_not_called()


# Evento, ambiente e origem

EVENTOS_INVALIDOS = {
    "nao-e-objeto": ["adventureworks"],
    "nulo": None,
    "vazio": {},
    "fonte-desconhecida": {"fonte": "sftp"},
    "fonte-nao-texto": {"fonte": ["bcb_ptax"]},
    "sales-order-header": evento("SalesOrderHeader"),
    "sales-order-detail": evento("SalesOrderDetail"),
    "sem-tabela": {"fonte": "adventureworks", "load_date": "2026-11-07"},
    "tabela-desconhecida": evento("Person"),
    "tabela-minuscula": evento("currency"),
    "tabela-nao-texto": evento(["Currency"]),
    "sem-load-date": {"fonte": "adventureworks", "tabela": "Currency"},
    "load-date-nulo": evento(load_date=None),
    "load-date-invalido": evento(load_date="2026-02-30"),
    "load-date-sem-separador": evento(load_date="20261107"),
    "tabela-campo-desconhecido": {**evento(), "x": 1},
    "tabela-com-moeda": {**evento(), "moeda": "USD"},
    "ptax-campo-desconhecido": {"fonte": "bcb_ptax", "x": 1},
    "ptax-com-load-date": {"fonte": "bcb_ptax", "load_date": "2026-11-07"},
    "ptax-com-tabela": {"fonte": "bcb_ptax", "tabela": "Currency"},
    "ptax-com-moeda": {"fonte": "bcb_ptax", "moeda": "USD"},
}


@pytest.mark.parametrize("invalido", EVENTOS_INVALIDOS.values(), ids=EVENTOS_INVALIDOS.keys())
def test_evento_invalido_e_permanente_sem_chamar_a_aws(monkeypatch, invalido):
    cliente = Mock()
    monkeypatch.setattr("datalake.transformacao.boto3.client", cliente)

    with pytest.raises(ErroPermanente):
        handler(invalido, None)

    cliente.assert_not_called()


@pytest.mark.parametrize("variavel", ["BUCKET_RAW", "BUCKET_SILVER", "GLUE_DATABASE_SILVER"])
@pytest.mark.parametrize("valor", [None, ""], ids=["ausente", "vazia"])
def test_variavel_de_ambiente_ausente_e_permanente_sem_chamar_a_aws(monkeypatch, variavel, valor):
    cliente = Mock()
    monkeypatch.setattr("datalake.transformacao.boto3.client", cliente)
    if valor is None:
        monkeypatch.delenv(variavel)
    else:
        monkeypatch.setenv(variavel, valor)

    with pytest.raises(ErroPermanente, match=variavel):
        handler(evento(), None)

    cliente.assert_not_called()


def test_objeto_de_origem_ausente_e_permanente_e_nao_grava(aws):
    s3, glue = aws

    with pytest.raises(ErroPermanente, match="ausente"):
        handler(evento(), None)

    assert chaves(s3) == []
    assert tabelas_glue(glue) == []


def test_ptax_sem_nenhum_objeto_e_permanente_e_nao_grava(aws):
    s3, glue = aws

    with pytest.raises(ErroPermanente, match="ausente"):
        handler(EVENTO_PTAX, None)

    assert chaves(s3) == []
    assert tabelas_glue(glue) == []


def test_bucket_de_origem_inexistente_nao_e_convertido(aws, monkeypatch):
    monkeypatch.setenv("BUCKET_RAW", "bucket-que-nao-existe")

    with pytest.raises(ClientError) as erro:
        handler(evento(), None)

    assert erro.value.response["Error"]["Code"] == "NoSuchBucket"


def test_bucket_de_destino_inexistente_nao_e_convertido(aws, monkeypatch):
    s3, _ = aws
    carregar(s3, CURRENCY_REAL)
    monkeypatch.setenv("BUCKET_SILVER", "bucket-que-nao-existe")

    with pytest.raises(ClientError) as erro:
        handler(evento(), None)

    assert erro.value.response["Error"]["Code"] == "NoSuchBucket"
