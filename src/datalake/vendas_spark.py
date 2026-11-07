"""Job Spark que leva SalesOrderHeader e SalesOrderDetail da raw para a silver e para o catálogo.

As regras são as da Lambda, em `datalake.regras`. A ordem é a garantia: quarentena, limite de
rejeição, Parquet temporário, cópia para `dados.parquet` e só então o catálogo.

Os executores importam só `datalake.regras`. Este módulo roda no driver e importa `pyspark` dentro
das funções que o usam, para a publicação ser testada sem ele.
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from functools import partial
from typing import Any

import boto3

from datalake.contratos import CONTRATOS, TABELAS_SPARK, Tabela
from datalake.fontes import chave_tabela
from datalake.ingestao import ErroPermanente, _data
from datalake.regras import _precisao_escala, _rejeicao, converter_particao, dividir_linhas
from datalake.transformacao import (
    Destino,
    _ler_objeto,
    _registrar_no_catalogo,
    aplicar_quarentena,
    destino_tabela,
    tabela_glue,
)

ARGUMENTOS = ("TABELA", "LOAD_DATE", "BUCKET_RAW", "BUCKET_SILVER", "GLUE_DATABASE_SILVER")

_POSICAO = "_posicao"
_MOTIVO = "_motivo"
_CONTEUDO = "_conteudo"
_ORDEM = "_ordem"


@dataclass(frozen=True)
class Argumentos:
    tabela: Tabela
    load_date: date
    bucket_raw: str
    bucket_silver: str
    banco: str


@dataclass(frozen=True)
class Lote:
    """Resultado da conversão, com as linhas válidas ainda por escrever em uma URI."""

    lidas: int
    gravadas: int
    rejeicoes: list[dict[str, Any]]
    escrever: Callable[[str], None]


Conversor = Callable[[bytes, Tabela, date], Lote]


def validar_argumentos(opcoes: Mapping[str, str]) -> Argumentos:
    """Valida o que veio do `getResolvedOptions`, que também devolve chaves próprias do Glue."""
    for nome in ARGUMENTOS:
        if not opcoes.get(nome):
            raise ErroPermanente(f"argumento {nome} ausente")
    nome = opcoes["TABELA"]
    if nome not in TABELAS_SPARK:
        raise ErroPermanente(f"tabela fora do job Spark: {nome!r}")
    return Argumentos(
        tabela=CONTRATOS[nome],
        load_date=_data({"LOAD_DATE": opcoes["LOAD_DATE"]}, "LOAD_DATE"),
        bucket_raw=opcoes["BUCKET_RAW"],
        bucket_silver=opcoes["BUCKET_SILVER"],
        banco=opcoes["GLUE_DATABASE_SILVER"],
    )


# Publicação


def prefixo_temporario(tabela: Tabela, load_date: date) -> str:
    return f"_tmp/adventureworks/{tabela.nome}/load_date={load_date.isoformat()}/"


def _chaves(s3: Any, bucket: str, prefixo: str) -> list[str]:
    paginas = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefixo)
    return [objeto["Key"] for pagina in paginas for objeto in pagina.get("Contents", [])]


def limpar_prefixo(s3: Any, bucket: str, prefixo: str) -> None:
    for key in _chaves(s3, bucket, prefixo):
        s3.delete_object(Bucket=bucket, Key=key)


def copiar_para_silver(s3: Any, bucket: str, prefixo: str, destino: Destino) -> None:
    """Copia o único `part-*` para `dados.parquet` e apaga o prefixo temporário."""
    # Só os filhos diretos: restos em subpastas, como _temporary/, não começam com "part-".
    relativas = [key[len(prefixo) :] for key in _chaves(s3, bucket, prefixo)]
    partes = [f"{prefixo}{nome}" for nome in relativas if nome.startswith("part-")]
    if len(partes) != 1:
        raise ErroPermanente(
            f"{destino.tabela_glue}: esperava um part-* em {prefixo}, achou {len(partes)}"
        )
    s3.copy_object(Bucket=bucket, Key=destino.key, CopySource={"Bucket": bucket, "Key": partes[0]})
    limpar_prefixo(s3, bucket, prefixo)


def _uri_s3(bucket: str, prefixo: str) -> str:
    return f"s3://{bucket}/{prefixo}"


def executar(
    argumentos: Argumentos,
    s3: Any,
    glue: Any,
    converter: Conversor,
    uri_temporaria: Callable[[str, str], str] = _uri_s3,
) -> dict[str, Any]:
    tabela, load_date = argumentos.tabela, argumentos.load_date
    silver = argumentos.bucket_silver
    destino = destino_tabela(tabela, load_date)

    corpo = _ler_objeto(s3, argumentos.bucket_raw, chave_tabela(tabela.origem, load_date))
    lote = converter(corpo, tabela, load_date)
    rejeitadas = len(lote.rejeicoes)
    if lote.lidas != lote.gravadas + rejeitadas:
        raise ErroPermanente(
            f"{destino.tabela_glue}: {lote.lidas} lidas, "
            f"{lote.gravadas} gravadas e {rejeitadas} rejeitadas"
        )

    aplicar_quarentena(s3, lote.rejeicoes, lote.lidas, destino, silver)

    prefixo = prefixo_temporario(tabela, load_date)
    limpar_prefixo(s3, silver, prefixo)
    lote.escrever(uri_temporaria(silver, prefixo))
    copiar_para_silver(s3, silver, prefixo, destino)

    entrada = tabela_glue(destino, silver, tabela.colunas_silver)
    _registrar_no_catalogo(glue, argumentos.banco, entrada)
    return {
        "tabela_glue": destino.tabela_glue,
        "bucket": silver,
        "key": destino.key,
        "lidas": lote.lidas,
        "gravadas": lote.gravadas,
        "rejeitadas": rejeitadas,
    }


# Spark


def _esquema(tabela: Tabela) -> Any:
    from pyspark.sql import types as t

    simples = {
        "int": t.IntegerType(),
        "boolean": t.BooleanType(),
        "string": t.StringType(),
        "date": t.DateType(),
        "timestamp": t.TimestampType(),
    }

    def tipo_spark(tipo: str) -> Any:
        return simples[tipo] if tipo in simples else t.DecimalType(*_precisao_escala(tipo))

    # Tudo anulável aqui, porque a linha rejeitada não tem valores. Ao escrever Parquet, o Spark
    # torna as colunas anuláveis de qualquer forma.
    return t.StructType(
        [
            t.StructField(_POSICAO, t.IntegerType()),
            t.StructField(_MOTIVO, t.StringType()),
            t.StructField(_CONTEUDO, t.StringType()),
            *(t.StructField(c.nome, tipo_spark(c.tipo)) for c in tabela.colunas_silver),
        ]
    )


def rdd_convertido(
    spark: Any, brutas: list[bytes], tabela: Tabela, load_date: date, particoes: int
) -> Any:
    # A função e o contrato vão aos executores por referência: eles importam só datalake.regras.
    numeradas = list(enumerate(brutas, start=1))
    return spark.sparkContext.parallelize(numeradas, particoes).mapPartitions(
        partial(converter_particao, tabela=tabela, load_date=load_date)
    )


def conversor_spark(spark: Any, particoes: int | None = None) -> Conversor:
    """Devolve o conversor do job. `particoes` existe para o teste forçar a divisão."""
    from pyspark.sql import Window
    from pyspark.sql import functions as f

    spark.conf.set("spark.sql.parquet.outputTimestampType", "TIMESTAMP_MILLIS")
    # Sem isso, datas antes de 1582 fariam o job falhar, e a Lambda as aceita.
    spark.conf.set("spark.sql.parquet.datetimeRebaseModeInWrite", "CORRECTED")

    def converter(corpo: bytes, tabela: Tabela, load_date: date) -> Lote:
        brutas = dividir_linhas(corpo)
        rdd = rdd_convertido(
            spark, brutas, tabela, load_date, particoes or spark.sparkContext.defaultParallelism
        )
        # Linhas recusadas caem em outros grupos, porque o motivo faz parte da janela. Entre as
        # válidas, a primeira posição fica, como na Lambda.
        janela = Window.partitionBy(_MOTIVO, *tabela.chave).orderBy(_POSICAO)
        marcadas = (
            spark.createDataFrame(rdd, _esquema(tabela))
            .withColumn(_ORDEM, f.row_number().over(janela))
            .withColumn(
                _MOTIVO,
                f.when(
                    f.col(_MOTIVO).isNull() & (f.col(_ORDEM) > 1), f.lit("duplicata")
                ).otherwise(f.col(_MOTIVO)),
            )
            .persist()
        )
        recusadas = (
            marcadas.filter(f.col(_MOTIVO).isNotNull())
            .select(_POSICAO, _MOTIVO, _CONTEUDO)
            .collect()
        )
        rejeicoes = [
            _rejeicao(linha[_POSICAO], linha[_MOTIVO], linha[_CONTEUDO])
            for linha in sorted(recusadas, key=lambda linha: linha[_POSICAO])
        ]
        validas = marcadas.filter(f.col(_MOTIVO).isNull())
        nomes = [coluna.nome for coluna in tabela.colunas_silver]

        def escrever(uri: str) -> None:
            try:
                # Ordenar depois do coalesce garante a ordem do arquivo, como na Lambda.
                (
                    validas.coalesce(1)
                    .sortWithinPartitions(_POSICAO)
                    .select(*nomes)
                    .write.mode("overwrite")
                    .option("compression", "snappy")
                    .parquet(uri)
                )
            finally:
                marcadas.unpersist()

        return Lote(len(brutas), validas.count(), rejeicoes, escrever)

    return converter


def main(opcoes: Mapping[str, str]) -> None:
    argumentos = validar_argumentos(opcoes)

    from pyspark.sql import SparkSession

    spark = SparkSession.builder.appName(f"vendas-silver-{argumentos.tabela.nome}").getOrCreate()
    saida = executar(argumentos, boto3.client("s3"), boto3.client("glue"), conversor_spark(spark))
    print(json.dumps(saida))
