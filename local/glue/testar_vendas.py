"""Testa o job de vendas no container do Glue, com caminhos locais e sem nenhuma chamada à AWS.

Roda com `scripts/testar-spark-local.sh`. S3 e catálogo são dublês sobre um diretório temporário;
o Spark, as regras e a publicação são os reais.
"""

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from botocore.exceptions import ClientError
from pyspark.sql import SparkSession

from datalake.contratos import CONTRATOS, TABELAS_SPARK
from datalake.fontes import chave_tabela
from datalake.ingestao import ErroPermanente
from datalake.regras import dividir_linhas
from datalake.transformacao import destino_tabela, parquet_em_bytes, transformar_tabela
from datalake.vendas_spark import (
    Argumentos,
    conversor_spark,
    executar,
    prefixo_temporario,
    rdd_convertido,
)

RAIZ = Path(__file__).resolve().parents[2]
FIXTURES = RAIZ / "tests" / "fixtures"
REAIS = RAIZ / "data" / "vendas"
ENTRADA = RAIZ / "src" / "glue_jobs" / "vendas_silver.py"

RAW = "raw"
SILVER = "silver"
BANCO = "silver_local"
LOAD_DATE = date(2026, 11, 7)
LINHAS_REAIS = {"SalesOrderHeader": 31465, "SalesOrderDetail": 121317}
MODULOS_PROIBIDOS_NO_EXECUTOR = (
    "boto3",
    "botocore",
    "pyarrow",
    "datalake.transformacao",
    "datalake.ingestao",
    "datalake.vendas_spark",
)


def conferir(condicao, mensagem):
    if not condicao:
        raise AssertionError(mensagem)


class S3Local:
    """Dublê das operações do S3 que o job usa, sobre um diretório."""

    def __init__(self, raiz):
        self.raiz = Path(raiz)

    def _caminho(self, bucket, key):
        return self.raiz / bucket / key

    def get_object(self, Bucket, Key):
        caminho = self._caminho(Bucket, Key)
        if not caminho.is_file():
            erro = {"Error": {"Code": "NoSuchKey", "Message": Key}}
            raise ClientError(erro, "GetObject")
        return {"Body": io.BytesIO(caminho.read_bytes())}

    def put_object(self, Bucket, Key, Body):
        caminho = self._caminho(Bucket, Key)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_bytes(Body)

    def delete_object(self, Bucket, Key):
        self._caminho(Bucket, Key).unlink(missing_ok=True)

    def copy_object(self, Bucket, Key, CopySource):
        origem = self._caminho(CopySource["Bucket"], CopySource["Key"])
        self.put_object(Bucket, Key, origem.read_bytes())

    def existe(self, bucket, key):
        return self._caminho(bucket, key).is_file()

    def get_paginator(self, _nome):
        return self

    def paginate(self, Bucket, Prefix):
        base = self.raiz / Bucket
        chaves = sorted(
            caminho.relative_to(base).as_posix() for caminho in base.rglob("*") if caminho.is_file()
        )
        return [{"Contents": [{"Key": key} for key in chaves if key.startswith(Prefix)]}]


class GlueLocal:
    """Dublê do catálogo que confere, na hora do registro, se o Parquet já foi publicado."""

    def __init__(self, s3):
        self.s3 = s3
        self.tabelas = []

    def create_table(self, DatabaseName, TableInput):
        pasta = TableInput["StorageDescriptor"]["Location"].removeprefix(f"s3://{SILVER}/")
        conferir("_tmp" not in pasta, f"catálogo aponta para o temporário: {pasta}")
        conferir(self.s3.existe(SILVER, f"{pasta}dados.parquet"), "catálogo antes do Parquet")
        self.tabelas.append((DatabaseName, TableInput["Name"]))


def argumentos_de(nome):
    return Argumentos(CONTRATOS[nome], LOAD_DATE, RAW, SILVER, BANCO)


def uri_local(raiz, bucket, prefixo):
    return f"file://{raiz}/{bucket}/{prefixo}"


# Entrada do job


def testar_entrada_com_argumentos_invalidos():
    validos = {
        "TABELA": "SalesOrderHeader",
        "LOAD_DATE": "2026-11-07",
        "BUCKET_RAW": RAW,
        "BUCKET_SILVER": SILVER,
        "GLUE_DATABASE_SILVER": BANCO,
    }
    casos = {
        "tabela fora de TABELAS_SPARK": ({**validos, "TABELA": "Customer"}, "tabela fora"),
        "data inválida": ({**validos, "LOAD_DATE": "07/11/2026"}, "LOAD_DATE"),
        "argumento ausente": (
            {k: v for k, v in validos.items() if k != "BUCKET_RAW"},
            "BUCKET_RAW",
        ),
    }
    for nome, (opcoes, esperado) in casos.items():
        comando = [sys.executable, str(ENTRADA)]
        for chave, valor in opcoes.items():
            comando += [f"--{chave}", valor]
        feito = subprocess.run(comando, capture_output=True, text=True, timeout=120, check=False)
        conferir(feito.returncode != 0, f"{nome}: a entrada terminou com código 0")
        conferir(esperado in feito.stderr, f"{nome}: stderr inesperado: {feito.stderr[-500:]}")
    print(f"ENTRADA_INVALIDA_OK casos={len(casos)}")


# Parquet lido de volta


def _sem_fuso(valor):
    """O Spark grava instantes em UTC. O horário de parede tem de ser o do arquivo de origem."""
    if isinstance(valor, datetime) and valor.tzinfo is not None:
        conferir(valor.utcoffset() == timedelta(0), f"timestamp fora de UTC: {valor!r}")
        return valor.replace(tzinfo=None)
    return valor


def conferir_valores(nome, parquet, linhas, colunas):
    lidas = parquet.to_pylist()
    conferir(len(lidas) == len(linhas), f"{nome}: {len(lidas)} linhas, esperava {len(linhas)}")
    for numero, (lida, esperada) in enumerate(zip(lidas, linhas), start=1):
        for coluna, valor in zip(colunas, esperada):
            obtido = _sem_fuso(lida[coluna.nome])
            conferir(
                type(obtido) is type(valor) and obtido == valor,
                f"{nome}, linha gravada {numero}, {coluna.nome}: {obtido!r} != {valor!r}",
            )


def conferir_tipos(nome, caminho, linhas, colunas):
    """Compara com o Parquet da Lambda. Devolve o que difere, que o relatório precisa mostrar."""
    do_spark = pq.ParquetFile(caminho)
    da_lambda = pq.ParquetFile(io.BytesIO(parquet_em_bytes(linhas, colunas)))
    conferir(
        do_spark.schema_arrow.names == da_lambda.schema_arrow.names == [c.nome for c in colunas],
        f"{nome}: nomes de coluna diferentes: {do_spark.schema_arrow.names}",
    )
    fuso = opcionais = 0
    for i, coluna in enumerate(colunas):
        tipo_spark = do_spark.schema_arrow.field(i).type
        tipo_lambda = da_lambda.schema_arrow.field(i).type
        if tipo_spark == pa.timestamp("ms", tz="UTC") and tipo_lambda == pa.timestamp("ms"):
            # O Spark só grava timestamp em milissegundos com isAdjustedToUTC=true.
            fuso += 1
        else:
            conferir(tipo_spark == tipo_lambda, f"{nome}.{coluna.nome}: {tipo_spark}")
        fisico = do_spark.schema.column(i).physical_type, da_lambda.schema.column(i).physical_type
        conferir(fisico[0] == fisico[1], f"{nome}.{coluna.nome}: físico {fisico}")
        anulaveis = do_spark.schema_arrow.field(i).nullable, da_lambda.schema_arrow.field(i).nullable
        opcionais += anulaveis[0] != anulaveis[1]

    metadados = do_spark.metadata
    for grupo in range(metadados.num_row_groups):
        for i in range(metadados.num_columns):
            compressao = metadados.row_group(grupo).column(i).compression
            conferir(compressao == "SNAPPY", f"{nome}, coluna {i}: {compressao}")
    return {"timestamp_utc_vs_sem_fuso": fuso, "required_vs_optional": opcionais}


# Fixture pequena


def _fixture_com_rejeicoes(nome):
    """Uma amostra limpa com casos de rejeição, a duplicata depois de uma quebra de partição."""
    limpas = (FIXTURES / f"{nome}.csv").read_bytes().split(b"\n")[:-1]
    campos = limpas[0].split(b"\t")
    # A posição 3 de Detail e 1 de Header só mudam um inteiro: a chave segue igual à da primeira.
    posicao_valor = 3 if nome == "SalesOrderDetail" else 1
    duplicata = list(campos)
    duplicata[posicao_valor] = b"99"
    invalida = list(campos)
    invalida[0] = b"abc"
    sujas = [
        b"\t".join(duplicata),
        b"colunas\ta menos",
        b"\t".join(invalida),
        limpas[1].replace(b"\t", b"\xff\t", 1),
    ]
    return b"\n".join([*limpas, *sujas]) + b"\n", len(limpas)


def testar_fixture(spark, raiz, nome):
    tabela = CONTRATOS[nome]
    corpo, limpas = _fixture_com_rejeicoes(nome)
    esperado = transformar_tabela(corpo, tabela, LOAD_DATE)
    conferir(len(esperado.rejeicoes) == 4, f"{nome}: fixture deveria ter 4 rejeições")

    lote = conversor_spark(spark, particoes=3)(corpo, tabela, LOAD_DATE)

    conferir(lote.rejeicoes == esperado.rejeicoes, f"{nome}: rejeições {lote.rejeicoes}")
    motivos = {item["motivo"].split(":")[0] for item in lote.rejeicoes}
    conferir(
        motivos == {"duplicata", "colunas_diferentes", "valor_invalido", "utf8_invalido"},
        f"{nome}: motivos {motivos}",
    )
    conferir(lote.lidas == limpas + 4, f"{nome}: lidas {lote.lidas}")
    conferir(lote.gravadas == limpas, f"{nome}: gravadas {lote.gravadas}")

    pasta = Path(raiz) / "fixture" / nome
    lote.escrever(f"file://{pasta}")
    partes = sorted(pasta.glob("part-*"))
    conferir(len(partes) == 1, f"{nome}: {len(partes)} part-*")

    parquet = pq.read_table(partes[0])
    conferir_valores(nome, parquet, esperado.linhas, tabela.colunas_silver)
    # A primeira linha ficou: a duplicata tem o inteiro alterado para 99.
    nome_valor = tabela.colunas[3 if nome == "SalesOrderDetail" else 1].nome
    primeiro = parquet.column(nome_valor)[0].as_py()
    conferir(primeiro != 99, f"{nome}: a duplicata venceu a primeira linha")
    print(
        f"FIXTURE_OK tabela={nome} lidas={lote.lidas} gravadas={lote.gravadas} "
        f"rejeitadas={len(lote.rejeicoes)} motivos={sorted(motivos)}"
    )


def testar_data_antiga(spark, raiz):
    """Datas antes de 1582 não podem falhar nem mudar no Parquet, como na Lambda."""
    tabela = CONTRATOS["SalesOrderDetail"]
    campos = (FIXTURES / "SalesOrderDetail.csv").read_bytes().split(b"\n")[0].split(b"\t")
    campos[-1] = b"1500-02-28 12:34:56.789"
    corpo = b"\t".join(campos) + b"\n"
    esperado = transformar_tabela(corpo, tabela, LOAD_DATE)
    conferir(not esperado.rejeicoes, f"linha antiga rejeitada: {esperado.rejeicoes}")

    lote = conversor_spark(spark)(corpo, tabela, LOAD_DATE)
    pasta = Path(raiz) / "antiga"
    lote.escrever(f"file://{pasta}")

    parquet = pq.read_table(next(pasta.glob("part-*")))
    conferir_valores("data antiga", parquet, esperado.linhas, tabela.colunas_silver)
    print("DATA_ANTIGA_OK")


def testar_executar_com_fixture(spark, raiz):
    """O fluxo do job: temporário antigo, quarentena antiga, cópia, limpeza e catálogo."""
    nome = "SalesOrderDetail"
    tabela = CONTRATOS[nome]
    s3 = S3Local(Path(raiz) / "fluxo")
    glue = GlueLocal(s3)
    destino = destino_tabela(tabela, LOAD_DATE)
    prefixo = prefixo_temporario(tabela, LOAD_DATE)
    uri = partial(uri_local, s3.raiz)
    converter = conversor_spark(spark, particoes=3)
    origem = chave_tabela(nome, LOAD_DATE)

    try:
        executar(argumentos_de(nome), s3, glue, converter, uri)
    except ErroPermanente as exc:
        conferir("ausente" in str(exc), f"objeto ausente: {exc}")
    else:
        raise AssertionError("objeto ausente não falhou")

    s3.put_object(RAW, origem, (FIXTURES / f"{nome}.csv").read_bytes())
    s3.put_object(SILVER, f"{prefixo}part-velho", b"resto")
    s3.put_object(SILVER, destino.quarentena, b"quarentena antiga")

    saida = executar(argumentos_de(nome), s3, glue, converter, uri)

    conferir(s3.existe(SILVER, destino.key), "dados.parquet não publicado")
    conferir(not s3.existe(SILVER, destino.quarentena), "quarentena antiga não foi apagada")
    conferir(not list(s3.paginate(SILVER, prefixo)[0]["Contents"]), "temporário não foi limpo")
    conferir(glue.tabelas == [(BANCO, destino.tabela_glue)], f"catálogo: {glue.tabelas}")
    conferir(
        set(saida) == {"tabela_glue", "bucket", "key", "lidas", "gravadas", "rejeitadas"},
        f"saída: {saida}",
    )

    # Acima de 1%: quarentena gravada, Parquet anterior intacto e catálogo sem nova chamada.
    anterior = s3.get_object(SILVER, destino.key)["Body"].read()
    corpo, _ = _fixture_com_rejeicoes(nome)
    s3.put_object(RAW, origem, corpo)
    try:
        executar(argumentos_de(nome), s3, glue, converter, uri)
    except ErroPermanente as exc:
        conferir("rejeitadas" in str(exc), f"limite: {exc}")
    else:
        raise AssertionError("limite de rejeição não falhou")
    conferir(s3.existe(SILVER, destino.quarentena), "limite sem quarentena")
    conferir(s3.get_object(SILVER, destino.key)["Body"].read() == anterior, "Parquet mudou")
    conferir(len(glue.tabelas) == 1, "catálogo chamado acima do limite")
    print(f"FLUXO_OK {json.dumps(saida)}")


# Arquivos reais


def _pico_kb(pid, campo="VmHWM"):
    for linha in Path(f"/proc/{pid}/status").read_text().splitlines():
        if linha.startswith(f"{campo}:"):
            return int(linha.split()[1])
    raise AssertionError(f"{campo} não encontrado para o processo {pid}")


def _pico_container_mb():
    return int(Path("/sys/fs/cgroup/memory.peak").read_text()) // 2**20


def _sondar_modulos(linhas):
    """Roda no executor, encadeada à conversão real, e devolve os módulos proibidos carregados."""
    list(linhas)
    return [[nome for nome in MODULOS_PROIBIDOS_NO_EXECUTOR if nome in sys.modules]]


def testar_executor_sem_boto3(spark, nome, corpo):
    rdd = rdd_convertido(spark, dividir_linhas(corpo), CONTRATOS[nome], LOAD_DATE, 2)
    achados = rdd.mapPartitions(_sondar_modulos).collect()
    conferir(len(achados) == 2, f"{nome}: esperava 2 partições, vieram {len(achados)}")
    conferir(achados == [[], []], f"{nome}: executor importou {achados}")
    print(f"EXECUTOR_OK tabela={nome} particoes={len(achados)} proibidos=nenhum")


def testar_real(spark, raiz, nome):
    corpo = (REAIS / f"{nome}.csv").read_bytes()
    linhas_arquivo = corpo.count(b"\n")
    conferir(
        linhas_arquivo == LINHAS_REAIS[nome],
        f"{nome}: o arquivo tem {linhas_arquivo} linhas, a tarefa diz {LINHAS_REAIS[nome]}",
    )

    s3 = S3Local(Path(raiz) / "real")
    glue = GlueLocal(s3)
    s3.put_object(RAW, chave_tabela(nome, LOAD_DATE), corpo)
    inicio = time.perf_counter()
    uri = partial(uri_local, s3.raiz)
    saida = executar(argumentos_de(nome), s3, glue, conversor_spark(spark), uri)
    segundos = time.perf_counter() - inicio

    print(json.dumps(saida))
    conferir(saida["lidas"] == linhas_arquivo, f"{nome}: lidas {saida['lidas']}")
    conferir(saida["rejeitadas"] == 0, f"{nome}: rejeitadas {saida['rejeitadas']}")
    conferir(saida["gravadas"] == linhas_arquivo, f"{nome}: gravadas {saida['gravadas']}")
    print(
        f"REAL_OK tabela={nome} linhas_arquivo={linhas_arquivo} lidas={saida['lidas']} "
        f"gravadas={saida['gravadas']} rejeitadas={saida['rejeitadas']} segundos={segundos:.1f} "
        f"jvm_pico_mb={_pico_kb(os.getppid()) // 1024} "
        f"python_driver_pico_mb={_pico_kb(os.getpid()) // 1024} "
        f"container_pico_mb={_pico_container_mb()}"
    )
    return s3, saida, corpo


def testar_paridade(nome, s3, saida, corpo):
    tabela = CONTRATOS[nome]
    esperado = transformar_tabela(corpo, tabela, LOAD_DATE)
    conferir(not esperado.rejeicoes, f"{nome}: a Lambda rejeitou {esperado.rejeicoes[:1]}")

    caminho = s3.raiz / saida["bucket"] / saida["key"]
    conferir_valores(nome, pq.read_table(caminho), esperado.linhas, tabela.colunas_silver)
    diferencas = conferir_tipos(nome, caminho, esperado.linhas, tabela.colunas_silver)
    logicos = {
        coluna.logical_type.type
        for coluna in (
            pq.ParquetFile(caminho).schema.column(i) for i in range(len(tabela.colunas_silver))
        )
    }
    print(
        f"PARIDADE_OK tabela={nome} linhas={len(esperado.linhas)} "
        f"colunas={len(tabela.colunas_silver)} diferencas_de_metadado={diferencas} "
        f"tipos_logicos={sorted(logicos)}"
    )


def main():
    print(
        f"AMBIENTE python={sys.version.split()[0]} pyarrow={pa.__version__} "
        f"tz={time.tzname[0]} tabelas={sorted(TABELAS_SPARK)}"
    )
    testar_entrada_com_argumentos_invalidos()
    spark = SparkSession.builder.appName("testar-vendas").getOrCreate()
    print(f"SPARK versao={spark.version} master={spark.sparkContext.master}")
    try:
        with tempfile.TemporaryDirectory() as raiz:
            for nome in ("SalesOrderHeader", "SalesOrderDetail"):
                testar_fixture(spark, raiz, nome)
            testar_data_antiga(spark, raiz)
            testar_executar_com_fixture(spark, raiz)
            reais = [(nome, *testar_real(spark, raiz, nome)) for nome in LINHAS_REAIS]
            for nome, s3, saida, corpo in reais:
                testar_paridade(nome, s3, saida, corpo)
                testar_executor_sem_boto3(spark, nome, corpo)
    finally:
        spark.stop()
    print("SPARK_VENDAS_OK")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 - qualquer falha termina em código diferente de zero
        traceback.print_exc()
        print("SPARK_VENDAS_FALHOU", file=sys.stderr)
        sys.exit(1)
