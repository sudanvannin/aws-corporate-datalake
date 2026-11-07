"""Testes do job de vendas sem `pyspark`: argumentos, regras dos executores e publicação no S3.

A conversão com Spark de verdade roda em `local/glue/testar_vendas.py`, no container do Glue.
Aqui, o conversor usa as mesmas regras por `transformar_tabela` e grava o `part-*` com `PutObject`.
"""

import importlib.util
import io
import json
import os
import runpy
import socket
import subprocess
import sys
import types
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import boto3
import pyarrow.parquet as pq
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

from datalake import vendas_spark
from datalake.contratos import CONTRATOS, TABELAS_SPARK
from datalake.fontes import chave_tabela
from datalake.ingestao import ErroPermanente
from datalake.regras import converter_particao, dividir_linhas
from datalake.transformacao import parquet_em_bytes, transformar_tabela
from datalake.vendas_spark import (
    ARGUMENTOS,
    Lote,
    executar,
    main,
    prefixo_temporario,
    validar_argumentos,
)

RAIZ = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures"
ENTRADA = RAIZ / "src" / "glue_jobs" / "vendas_silver.py"
SCRIPT = RAIZ / "scripts" / "testar-spark-local.sh"

RAW = "bucket-raw-de-teste"
SILVER = "bucket-silver-de-teste"
BANCO = "silver_de_teste"
LOAD_DATE = date(2026, 11, 7)
NOME = "SalesOrderDetail"
TABELA = CONTRATOS[NOME]
CORPO = (FIXTURES / f"{NOME}.csv").read_bytes()
DADOS = "adventureworks/vendas/sales_order_detail/dados.parquet"
TEMPORARIO = "_tmp/adventureworks/sales_order_detail/load_date=2026-11-07/"
QUARENTENA = "_quarentena/adventureworks/sales_order_detail/load_date=2026-11-07/rejeitadas.jsonl"
TABELA_GLUE = "vendas_sales_order_detail"

OPCOES = {
    "TABELA": NOME,
    "LOAD_DATE": "2026-11-07",
    "BUCKET_RAW": RAW,
    "BUCKET_SILVER": SILVER,
    "GLUE_DATABASE_SILVER": BANCO,
}
ARGS = validar_argumentos(OPCOES)


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    def recusar(*_args, **_kwargs):
        raise AssertionError("teste padrão tentou usar a rede")

    monkeypatch.setattr(socket.socket, "connect", recusar)


@pytest.fixture
def aws():
    with mock_aws():
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket=RAW)
        s3.create_bucket(Bucket=SILVER)
        glue = boto3.client("glue", region_name="us-east-1")
        glue.create_database(DatabaseInput={"Name": BANCO})
        yield s3, glue


def conversor_de_teste(s3, partes=("part-00000-abc.snappy.parquet",), extras=()):
    """Substitui o Spark: mesmas regras e `escrever` que grava objetos na URI recebida."""
    chamadas = []

    def converter(corpo, tabela, load_date):
        resultado = transformar_tabela(corpo, tabela, load_date)

        def escrever(uri):
            chamadas.append(uri)
            bucket, _, prefixo = uri.removeprefix("s3://").partition("/")
            parquet = parquet_em_bytes(resultado.linhas, tabela.colunas_silver)
            for parte in partes:
                s3.put_object(Bucket=bucket, Key=f"{prefixo}{parte}", Body=parquet)
            for extra in extras:
                s3.put_object(Bucket=bucket, Key=f"{prefixo}{extra}", Body=b"")

        return Lote(resultado.lidas, len(resultado.linhas), resultado.rejeicoes, escrever)

    converter.chamadas = chamadas
    return converter


def colocar_origem(s3, corpo=CORPO):
    s3.put_object(Bucket=RAW, Key=chave_tabela(NOME, LOAD_DATE), Body=corpo)


def chaves(s3, bucket=SILVER, prefixo=""):
    resposta = s3.list_objects_v2(Bucket=bucket, Prefix=prefixo)
    return [objeto["Key"] for objeto in resposta.get("Contents", [])]


def tabelas_no_catalogo(glue):
    return [tabela["Name"] for tabela in glue.get_tables(DatabaseName=BANCO)["TableList"]]


def corpo_com_rejeicoes(limpas, sujas):
    linhas = CORPO.split(b"\n")[0].split(b"\t")
    saida = []
    for detalhe in range(1, limpas + 1):
        campos = list(linhas)
        campos[1] = str(detalhe).encode()
        saida.append(b"\t".join(campos))
    saida.extend(b"colunas\ta menos" for _ in range(sujas))
    return b"\n".join(saida) + b"\n"


# Publicação


def test_copia_para_dados_parquet_e_limpa_o_temporario(aws):
    s3, glue = aws
    colocar_origem(s3)
    s3.put_object(Bucket=SILVER, Key=f"{TEMPORARIO}part-resto-de-outra-execucao", Body=b"velho")
    converter = conversor_de_teste(s3, extras=("_SUCCESS",))

    saida = executar(ARGS, s3, glue, converter)

    assert converter.chamadas == [f"s3://{SILVER}/{TEMPORARIO}"]
    assert chaves(s3) == [DADOS]
    corpo = s3.get_object(Bucket=SILVER, Key=DADOS)["Body"].read()
    esperado = transformar_tabela(CORPO, TABELA, LOAD_DATE)
    lido = pq.read_table(io.BytesIO(corpo))
    assert lido.num_rows == len(esperado.linhas) == 12
    assert lido.column_names == [c.nome for c in TABELA.colunas_silver]
    assert saida == {
        "tabela_glue": TABELA_GLUE,
        "bucket": SILVER,
        "key": DADOS,
        "lidas": 12,
        "gravadas": 12,
        "rejeitadas": 0,
    }


def test_prefixo_temporario_segue_o_contrato():
    assert prefixo_temporario(TABELA, LOAD_DATE) == TEMPORARIO


@pytest.mark.parametrize(
    "partes",
    [("part-00000.parquet", "part-00001.parquet"), ()],
    ids=["dois_part", "nenhum_part"],
)
def test_quantidade_errada_de_part_e_falha_e_nada_e_publicado(aws, partes):
    s3, glue = aws
    colocar_origem(s3)

    with pytest.raises(ErroPermanente, match=rf"achou {len(partes)}"):
        executar(ARGS, s3, glue, conversor_de_teste(s3, partes=partes))

    assert DADOS not in chaves(s3)
    assert tabelas_no_catalogo(glue) == []


def test_part_em_subpasta_nao_conta(aws):
    s3, glue = aws
    colocar_origem(s3)
    converter = conversor_de_teste(s3, extras=("_temporary/0/part-00001.parquet",))

    executar(ARGS, s3, glue, converter)

    assert chaves(s3) == [DADOS]


def test_acima_de_um_por_cento_ha_quarentena_sem_parquet_nem_catalogo(aws):
    s3, glue = aws
    colocar_origem(s3, corpo_com_rejeicoes(limpas=98, sujas=2))
    converter = conversor_de_teste(s3)

    with pytest.raises(ErroPermanente, match="2 rejeitadas em 100 lidas"):
        executar(ARGS, s3, glue, converter)

    assert chaves(s3) == [QUARENTENA]
    assert converter.chamadas == []
    assert tabelas_no_catalogo(glue) == []
    linhas = s3.get_object(Bucket=SILVER, Key=QUARENTENA)["Body"].read().decode().splitlines()
    assert json.loads(linhas[0]) == {
        "linha": 99,
        "motivo": "colunas_diferentes",
        "conteudo": "colunas\ta menos",
    }


def test_acima_do_limite_a_silver_anterior_fica(aws):
    s3, glue = aws
    s3.put_object(Bucket=SILVER, Key=DADOS, Body=b"parquet anterior")
    colocar_origem(s3, corpo_com_rejeicoes(limpas=1, sujas=1))

    with pytest.raises(ErroPermanente):
        executar(ARGS, s3, glue, conversor_de_teste(s3))

    assert s3.get_object(Bucket=SILVER, Key=DADOS)["Body"].read() == b"parquet anterior"


def test_exatamente_um_por_cento_publica_com_quarentena(aws):
    s3, glue = aws
    colocar_origem(s3, corpo_com_rejeicoes(limpas=99, sujas=1))

    saida = executar(ARGS, s3, glue, conversor_de_teste(s3))

    assert (saida["lidas"], saida["gravadas"], saida["rejeitadas"]) == (100, 99, 1)
    assert chaves(s3) == [QUARENTENA, DADOS]


def test_zero_linhas_e_falha(aws):
    s3, glue = aws
    colocar_origem(s3, b"")

    with pytest.raises(ErroPermanente, match="0 rejeitadas em 0 lidas"):
        executar(ARGS, s3, glue, conversor_de_teste(s3))

    assert chaves(s3) == []
    assert tabelas_no_catalogo(glue) == []


def test_sem_rejeicoes_apaga_a_quarentena_anterior(aws):
    s3, glue = aws
    colocar_origem(s3)
    s3.put_object(Bucket=SILVER, Key=QUARENTENA, Body=b"antiga")

    executar(ARGS, s3, glue, conversor_de_teste(s3))

    assert QUARENTENA not in chaves(s3)


def test_catalogo_vem_depois_da_copia(aws):
    s3, _ = aws
    colocar_origem(s3)
    vistos = []
    glue = Mock()
    glue.create_table.side_effect = lambda **_: vistos.append(chaves(s3))

    executar(ARGS, s3, glue, conversor_de_teste(s3))

    assert vistos == [[DADOS]]


def test_falha_na_copia_nao_chama_o_catalogo(aws):
    s3, _ = aws
    colocar_origem(s3)
    erro = ClientError({"Error": {"Code": "InternalError", "Message": "falhou"}}, "CopyObject")
    s3_que_falha = Mock(wraps=s3)
    s3_que_falha.copy_object.side_effect = erro
    glue = Mock()

    with pytest.raises(ClientError) as capturado:
        executar(ARGS, s3_que_falha, glue, conversor_de_teste(s3))

    assert capturado.value is erro
    glue.create_table.assert_not_called()
    glue.update_table.assert_not_called()
    assert DADOS not in chaves(s3)


def test_reexecucao_depois_de_falha_na_copia_limpa_o_temporario_e_publica(aws):
    s3, glue = aws
    colocar_origem(s3)
    s3_que_falha = Mock(wraps=s3)
    s3_que_falha.copy_object.side_effect = ClientError(
        {"Error": {"Code": "InternalError", "Message": "falhou"}}, "CopyObject"
    )
    with pytest.raises(ClientError):
        executar(ARGS, s3_que_falha, glue, conversor_de_teste(s3))
    assert chaves(s3, prefixo=TEMPORARIO)

    executar(ARGS, s3, glue, conversor_de_teste(s3))

    assert chaves(s3) == [DADOS]
    assert tabelas_no_catalogo(glue) == [TABELA_GLUE]


def test_falha_no_catalogo_aparece_e_o_parquet_ja_e_o_novo(aws):
    s3, _ = aws
    colocar_origem(s3)
    erro = ClientError({"Error": {"Code": "InternalError", "Message": "falhou"}}, "CreateTable")
    glue = Mock()
    glue.create_table.side_effect = erro

    with pytest.raises(ClientError) as capturado:
        executar(ARGS, s3, glue, conversor_de_teste(s3))

    assert capturado.value is erro
    assert chaves(s3) == [DADOS]


def test_catalogo_recebe_a_pasta_final_e_os_tipos_do_contrato(aws):
    s3, glue = aws
    colocar_origem(s3)

    executar(ARGS, s3, glue, conversor_de_teste(s3))
    executar(ARGS, s3, glue, conversor_de_teste(s3))

    assert tabelas_no_catalogo(glue) == [TABELA_GLUE]
    tabela = glue.get_table(DatabaseName=BANCO, Name=TABELA_GLUE)["Table"]
    descritor = tabela["StorageDescriptor"]
    assert descritor["Location"] == f"s3://{SILVER}/adventureworks/vendas/sales_order_detail/"
    assert "_tmp" not in descritor["Location"]
    assert tabela["Parameters"] == {"classification": "parquet"}
    assert [(c["Name"], c["Type"]) for c in descritor["Columns"]] == [
        (c.nome, c.tipo) for c in TABELA.colunas_silver
    ]


def test_reexecucao_deixa_um_unico_parquet_com_as_mesmas_linhas(aws):
    s3, glue = aws
    colocar_origem(s3)

    executar(ARGS, s3, glue, conversor_de_teste(s3))
    primeira = s3.get_object(Bucket=SILVER, Key=DADOS)["Body"].read()
    executar(ARGS, s3, glue, conversor_de_teste(s3))

    assert chaves(s3) == [DADOS]
    assert pq.read_table(io.BytesIO(primeira)).equals(
        pq.read_table(io.BytesIO(s3.get_object(Bucket=SILVER, Key=DADOS)["Body"].read()))
    )


def test_objeto_ausente_e_falha_sem_converter(aws):
    s3, glue = aws
    converter = Mock()

    with pytest.raises(ErroPermanente, match="objeto de origem ausente"):
        executar(ARGS, s3, glue, converter)

    converter.assert_not_called()
    assert chaves(s3) == []


def test_contagens_que_nao_fecham_sao_falha_antes_de_publicar(aws):
    s3, glue = aws
    colocar_origem(s3)
    escrever = Mock()

    with pytest.raises(ErroPermanente, match="10 lidas, 9 gravadas e 0 rejeitadas"):
        executar(ARGS, s3, glue, lambda *_: Lote(10, 9, [], escrever))

    escrever.assert_not_called()
    assert chaves(s3) == []


# Argumentos


@pytest.mark.parametrize("nome", sorted(TABELAS_SPARK))
def test_argumentos_validos_ignoram_as_chaves_proprias_do_glue(nome):
    argumentos = validar_argumentos({**OPCOES, "TABELA": nome, "JOB_ID": "qualquer"})

    assert argumentos.tabela is CONTRATOS[nome]
    assert argumentos.load_date == LOAD_DATE
    assert (argumentos.bucket_raw, argumentos.bucket_silver) == (RAW, SILVER)
    assert argumentos.banco == BANCO


@pytest.mark.parametrize(
    ("opcoes", "mensagem"),
    [
        ({**OPCOES, "TABELA": "Customer"}, "tabela fora"),
        ({**OPCOES, "TABELA": "NaoExiste"}, "tabela fora"),
        ({**OPCOES, "LOAD_DATE": "07/11/2026"}, "LOAD_DATE"),
        ({**OPCOES, "LOAD_DATE": "20261107"}, "LOAD_DATE"),
        ({**OPCOES, "BUCKET_RAW": ""}, "BUCKET_RAW"),
        *(
            ({k: v for k, v in OPCOES.items() if k != ausente}, ausente)
            for ausente in ARGUMENTOS
        ),
    ],
)
def test_argumento_invalido_falha_sem_chamar_a_aws(monkeypatch, opcoes, mensagem):
    cliente = Mock(side_effect=AssertionError("tentou criar um cliente da AWS"))
    monkeypatch.setattr(vendas_spark.boto3, "client", cliente)

    with pytest.raises(ErroPermanente, match=mensagem):
        main(opcoes)

    cliente.assert_not_called()


@pytest.fixture
def awsglue_falso(monkeypatch):
    utils = types.ModuleType("awsglue.utils")
    utils.getResolvedOptions = Mock(return_value=dict(OPCOES))
    pacote = types.ModuleType("awsglue")
    pacote.utils = utils
    monkeypatch.setitem(sys.modules, "awsglue", pacote)
    monkeypatch.setitem(sys.modules, "awsglue.utils", utils)
    return utils


def test_entrada_le_os_argumentos_e_chama_o_modulo(monkeypatch, awsglue_falso):
    principal = Mock()
    monkeypatch.setattr(vendas_spark, "main", principal)
    monkeypatch.setattr(sys, "argv", ["vendas_silver.py", "--TABELA", NOME])

    runpy.run_path(str(ENTRADA), run_name="__main__")

    awsglue_falso.getResolvedOptions.assert_called_once_with(sys.argv, list(ARGUMENTOS))
    principal.assert_called_once_with(OPCOES)


def test_entrada_termina_em_falha_com_tabela_fora_do_job(awsglue_falso):
    awsglue_falso.getResolvedOptions.return_value = {**OPCOES, "TABELA": "Customer"}

    with pytest.raises(ErroPermanente, match="tabela fora"):
        runpy.run_path(str(ENTRADA), run_name="__main__")


def test_saida_do_job_e_uma_linha_json(monkeypatch, capsys, aws):
    s3, glue = aws
    colocar_origem(s3)
    sessao = Mock()
    pyspark = types.ModuleType("pyspark")
    pyspark_sql = types.ModuleType("pyspark.sql")
    pyspark_sql.SparkSession = sessao
    monkeypatch.setitem(sys.modules, "pyspark", pyspark)
    monkeypatch.setitem(sys.modules, "pyspark.sql", pyspark_sql)
    monkeypatch.setattr(vendas_spark, "conversor_spark", lambda _spark: conversor_de_teste(s3))
    monkeypatch.setattr(vendas_spark.boto3, "client", {"s3": s3, "glue": glue}.__getitem__)

    main(OPCOES)

    assert json.loads(capsys.readouterr().out.strip()) == {
        "tabela_glue": TABELA_GLUE,
        "bucket": SILVER,
        "key": DADOS,
        "lidas": 12,
        "gravadas": 12,
        "rejeitadas": 0,
    }


# Regras dos executores


def test_pyspark_nao_existe_no_venv():
    assert importlib.util.find_spec("pyspark") is None


@pytest.mark.parametrize(
    ("modulo", "bloqueados"),
    [
        ("datalake.regras", ("boto3", "botocore", "pyarrow", "pyspark", "datalake.ingestao")),
        ("datalake.vendas_spark", ("pyspark",)),
    ],
)
def test_modulo_importa_sem_o_que_nao_pode_depender(modulo, bloqueados):
    bloqueio = "; ".join(f"sys.modules[{nome!r}] = None" for nome in bloqueados)
    codigo = f"import sys; {bloqueio}; import {modulo}"
    # Sem SYSTEMROOT, o Python no Windows não inicializa o módulo de números aleatórios.
    ambiente = {"PYTHONPATH": str(RAIZ / "src"), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}

    feito = subprocess.run(
        [sys.executable, "-c", codigo], capture_output=True, text=True, env=ambiente, check=False
    )

    assert feito.returncode == 0, feito.stderr


def _particao(corpo, tabela):
    numeradas = enumerate(dividir_linhas(corpo), start=1)
    return list(converter_particao(numeradas, tabela, LOAD_DATE))


@pytest.mark.parametrize("nome", sorted(TABELAS_SPARK))
def test_particao_converte_como_a_lambda(nome):
    tabela = CONTRATOS[nome]
    corpo = (FIXTURES / f"{nome}.csv").read_bytes()
    esperado = transformar_tabela(corpo, tabela, LOAD_DATE)
    assert esperado.rejeicoes == []
    assert len(esperado.linhas) == 12

    obtidas = _particao(corpo, tabela)

    assert [linha[0] for linha in obtidas] == list(range(1, 13))
    assert all(linha[1] is None for linha in obtidas)
    for linha, valores in zip(obtidas, esperado.linhas, strict=True):
        convertidos = tuple(
            valor.replace(tzinfo=None) if isinstance(valor, datetime) else valor
            for valor in linha[3:]
        )
        assert convertidos == valores


def test_particao_marca_utc_sem_mudar_o_horario():
    campos = CORPO.split(b"\n")[0].split(b"\t")
    campos[-1] = b"2022-05-30 12:34:56.789"

    linha = _particao(b"\t".join(campos), TABELA)[0]

    nomes = [c.nome for c in TABELA.colunas_silver]
    instante = linha[3 + nomes.index("modified_date")]
    assert instante == datetime(2022, 5, 30, 12, 34, 56, 789000, tzinfo=timezone.utc)
    assert linha[3 + nomes.index("load_date")] == LOAD_DATE
    assert linha[3 + nomes.index("unit_price")] == Decimal("2024.9940")


@pytest.mark.parametrize(
    ("bruta", "motivo", "conteudo"),
    [
        (b"a\tb", "colunas_diferentes", "a\tb"),
        (b"\xff", "utf8_invalido", "\\xff"),
    ],
)
def test_particao_devolve_a_recusa_sem_valores(bruta, motivo, conteudo):
    linha = list(converter_particao([(7, bruta)], TABELA, LOAD_DATE))[0]

    assert linha[:3] == (7, motivo, conteudo)
    assert linha[3:] == (None,) * len(TABELA.colunas_silver)


def test_particao_mantem_o_motivo_da_lambda_para_valor_invalido():
    campos = CORPO.split(b"\n")[0].split(b"\t")
    campos[3] = b"abc"
    corpo = b"\t".join(campos) + b"\n"

    linha = _particao(corpo, TABELA)[0]

    assert linha[1] == transformar_tabela(corpo, TABELA, LOAD_DATE).rejeicoes[0]["motivo"]
    assert linha[1] == "valor_invalido:order_qty"


# Script


def test_script_segue_as_regras_do_smoke():
    corpo = SCRIPT.read_bytes()

    assert b"\r" not in corpo
    texto = corpo.decode()
    assert "set -euo pipefail" in texto
    assert 'cd "$raiz"' in texto
    assert "o Docker não está disponível" in texto
    assert "local/glue/testar_vendas.py" in texto
    assert "data/vendas" in texto
