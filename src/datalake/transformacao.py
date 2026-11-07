"""Lambda que leva uma tabela pequena ou o PTAX da raw para a silver e para o catálogo.

A ordem é a garantia: quarentena, limite de rejeição, Parquet e só então o catálogo.
As novas tentativas são da Step Functions, que decide pelo nome das exceções.
"""

import io
import json
import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from typing import Any

import boto3
import pyarrow as pa
import pyarrow.parquet as pq
from botocore.exceptions import ClientError

from datalake.contratos import COLUNAS_PTAX, CONTRATOS, TABELAS_SPARK, Coluna, Tabela
from datalake.fontes import MOEDAS, chave_tabela
from datalake.ingestao import ErroPermanente, _data, _recusar_campos_desconhecidos

CAMPOS_TABELA = frozenset({"fonte", "tabela", "load_date"})
CAMPOS_PTAX = frozenset({"fonte"})
CAMPOS_REGISTRO_PTAX = frozenset(c.origem for c in COLUNAS_PTAX) - {"moeda=", "load_date="}
PREFIXO_PTAX = "bcb/ptax/"

_INT_MAXIMO = 2**31 - 1
_INT_MINIMO = -(2**31)

# ASCII explícito: int() e Decimal() aceitariam outras formas, como "1_000" e dígitos árabes.
_INTEIRO = re.compile(r"-?[0-9]{1,10}")
_DECIMAL = re.compile(r"-?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)")
_DATA = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")
_TIMESTAMP = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2}) ([0-9]{2}):([0-9]{2}):([0-9]{2})")
_TIPO_DECIMAL = re.compile(r"decimal\((\d+),(\d+)\)")
_CHAVE_PTAX = re.compile(r"bcb/ptax/moeda=([^/]+)/load_date=([^/]+)/[^/]+\.json")

_SERDE_PARQUET = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
_ENTRADA_PARQUET = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
_SAIDA_PARQUET = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"


class _Recusado(Exception):
    """Valor fora do contrato. O argumento é o código do motivo, sem o valor."""


@dataclass(frozen=True)
class Resultado:
    linhas: list[tuple[Any, ...]]
    rejeicoes: list[dict[str, Any]]
    lidas: int
    sobrepostas: int = 0


@dataclass(frozen=True)
class Destino:
    tabela_glue: str
    pasta: str
    quarentena: str

    @property
    def key(self) -> str:
        return f"{self.pasta}dados.parquet"


DESTINO_PTAX = Destino(
    "bcb_ptax_cotacao", "bcb/ptax_cotacao/", "_quarentena/bcb/ptax_cotacao/rejeitadas.jsonl"
)


def destino_tabela(tabela: Tabela, load_date: date) -> Destino:
    return Destino(
        tabela_glue=f"{tabela.dominio}_{tabela.nome}",
        pasta=f"adventureworks/{tabela.dominio}/{tabela.nome}/",
        quarentena=(
            f"_quarentena/adventureworks/{tabela.nome}/"
            f"load_date={load_date.isoformat()}/rejeitadas.jsonl"
        ),
    )


# Conversão de valores


def _para_data(texto: str) -> date:
    achado = _DATA.fullmatch(texto)
    if achado is None:
        raise _Recusado("valor_invalido")
    try:
        return date(*map(int, achado.groups()))
    except ValueError as exc:
        raise _Recusado("valor_invalido") from exc


def _para_timestamp(texto: str, casas: range = range(3, 4)) -> datetime:
    """Aceita `AAAA-MM-DD HH:MM:SS` com ou sem a fração, em uma das quantidades de casas."""
    base, ponto, fracao = texto.partition(".")
    achado = _TIMESTAMP.fullmatch(base)
    if achado is None or (
        ponto and not (len(fracao) in casas and fracao.isascii() and fracao.isdigit())
    ):
        raise _Recusado("valor_invalido")
    try:
        return datetime(*map(int, achado.groups()), int(fracao.ljust(6, "0")))
    except ValueError as exc:
        raise _Recusado("valor_invalido") from exc


def _para_inteiro(texto: str) -> int:
    if _INTEIRO.fullmatch(texto) is None:
        raise _Recusado("valor_invalido")
    valor = int(texto)
    if not _INT_MINIMO <= valor <= _INT_MAXIMO:
        raise _Recusado("valor_invalido")
    return valor


def _para_booleano(texto: str) -> bool:
    if texto not in ("0", "1"):
        raise _Recusado("valor_invalido")
    return texto == "1"


def _conferir_decimal(valor: Decimal, precisao: int, escala: int) -> Decimal:
    if not valor.is_finite():
        raise _Recusado("valor_invalido")
    # Nunca arredondar: nem aqui, nem em abs(), que aplicaria a precisão do contexto.
    expoente = valor.as_tuple().exponent
    if isinstance(expoente, int) and -expoente > escala:
        raise _Recusado("escala_maior")
    if valor.copy_abs() >= 10 ** (precisao - escala):
        raise _Recusado("valor_invalido")
    return valor


def _precisao_escala(tipo: str) -> tuple[int, int]:
    achado = _TIPO_DECIMAL.fullmatch(tipo)
    if achado is None:
        raise ValueError(f"tipo não é decimal: {tipo}")
    return int(achado[1]), int(achado[2])


@lru_cache
def _conversor(tipo: str) -> Callable[[str], Any]:
    simples: dict[str, Callable[[str], Any]] = {
        "int": _para_inteiro,
        "boolean": _para_booleano,
        "string": str,
        "date": _para_data,
        "timestamp": _para_timestamp,
    }
    if tipo in simples:
        return simples[tipo]
    precisao, escala = _precisao_escala(tipo)

    def para_decimal(texto: str) -> Decimal:
        if _DECIMAL.fullmatch(texto) is None:
            raise _Recusado("valor_invalido")
        return _conferir_decimal(Decimal(texto), precisao, escala)

    return para_decimal


# Regras de linha


def _converter_linha(texto: str, colunas: tuple[Coluna, ...]) -> list[Any]:
    campos = texto.split("\t")
    if len(campos) != len(colunas):
        raise _Recusado("colunas_diferentes")
    valores = []
    for campo, coluna in zip(campos, colunas):
        limpo = campo.rstrip(" ")
        if not limpo:
            if not coluna.anulavel:
                raise _Recusado(f"nulo_proibido:{coluna.nome}")
            valores.append(None)
            continue
        try:
            valores.append(_conversor(coluna.tipo)(limpo))
        except _Recusado as exc:
            raise _Recusado(f"{exc.args[0]}:{coluna.nome}") from exc
    return valores


def _rejeicao(linha: int | str, motivo: str, conteudo: str) -> dict[str, Any]:
    return {"linha": linha, "motivo": motivo, "conteudo": conteudo}


def transformar_tabela(corpo: bytes, tabela: Tabela, load_date: date) -> Resultado:
    """Separa as linhas de um CSV da raw em válidas, na ordem do arquivo, e rejeitadas."""
    # Só LF: str.splitlines cortaria também em separadores que podem estar dentro de um campo.
    brutas = corpo.split(b"\n")
    if not brutas[-1]:
        brutas.pop()

    nomes = [coluna.nome for coluna in tabela.colunas]
    posicoes_chave = [nomes.index(nome) for nome in tabela.chave]
    posicoes_silver = [i for i, coluna in enumerate(tabela.colunas) if coluna.na_silver]

    vistas: set[tuple[Any, ...]] = set()
    linhas: list[tuple[Any, ...]] = []
    rejeicoes: list[dict[str, Any]] = []
    for numero, bruta in enumerate(brutas, start=1):
        try:
            texto = bruta.decode("utf-8")
        except UnicodeDecodeError:
            rejeicoes.append(_rejeicao(numero, "utf8_invalido", _texto_cru(bruta)))
            continue
        try:
            valores = _converter_linha(texto, tabela.colunas)
        except _Recusado as exc:
            rejeicoes.append(_rejeicao(numero, exc.args[0], texto))
            continue
        chave = tuple(valores[i] for i in posicoes_chave)
        if chave in vistas:
            rejeicoes.append(_rejeicao(numero, "duplicata", texto))
            continue
        vistas.add(chave)
        linhas.append((*(valores[i] for i in posicoes_silver), load_date))
    return Resultado(linhas, rejeicoes, lidas=len(brutas))


# PTAX


def _texto_json(valor: Any) -> str:
    """Serializa o que veio do JSON, mantendo os números como no texto original."""
    if isinstance(valor, Decimal):
        return str(valor)
    if isinstance(valor, dict):
        itens = (f"{json.dumps(k, ensure_ascii=False)}:{_texto_json(v)}" for k, v in valor.items())
        return "{" + ",".join(itens) + "}"
    if isinstance(valor, list):
        return "[" + ",".join(_texto_json(item) for item in valor) + "]"
    return json.dumps(valor, ensure_ascii=False)


def _decimal_ptax(registro: dict[str, Any], coluna: Coluna) -> Decimal:
    valor = registro[coluna.origem]
    if valor is None:
        raise _Recusado(f"nulo_proibido:{coluna.nome}")
    if not isinstance(valor, Decimal):
        raise _Recusado(f"valor_invalido:{coluna.nome}")
    try:
        return _conferir_decimal(valor, *_precisao_escala(coluna.tipo))
    except _Recusado as exc:
        raise _Recusado(f"{exc.args[0]}:{coluna.nome}") from exc


def _texto_ptax(registro: dict[str, Any], campo: str, nome: str) -> str:
    valor = registro[campo]
    if valor is None:
        raise _Recusado(f"nulo_proibido:{nome}")
    if not isinstance(valor, str):
        raise _Recusado(f"valor_invalido:{nome}")
    limpo = valor.rstrip(" ")
    if not limpo:
        raise _Recusado(f"nulo_proibido:{nome}")
    return limpo


def _converter_registro(
    registro: Any, moeda: str, load_date: date
) -> tuple[tuple[str, str, str], datetime, tuple[Any, ...]]:
    """Devolve a chave com o texto original da data e hora, o instante exato e a linha."""
    if not isinstance(registro, dict):
        raise _Recusado("registro_invalido")
    if registro.keys() != CAMPOS_REGISTRO_PTAX:
        raise _Recusado("campos_diferentes")

    texto_data_hora = _texto_ptax(registro, "dataHoraCotacao", "data_hora_cotacao")
    tipo_boletim = _texto_ptax(registro, "tipoBoletim", "tipo_boletim")
    try:
        # O BCB manda de nenhuma a seis casas decimais. A silver guarda milissegundos.
        instante = _para_timestamp(texto_data_hora, casas=range(1, 7))
    except _Recusado as exc:
        raise _Recusado(f"{exc.args[0]}:data_hora_cotacao") from exc

    decimais = [
        _decimal_ptax(registro, coluna) for coluna in COLUNAS_PTAX if coluna.tipo == "decimal(13,5)"
    ]
    linha = (
        moeda,
        instante.replace(microsecond=instante.microsecond // 1000 * 1000),
        instante.date(),
        tipo_boletim,
        *decimais,
        load_date,
    )
    return (moeda, texto_data_hora, tipo_boletim), instante, linha


def _origem_ptax(key: str) -> tuple[str, date] | None:
    achado = _CHAVE_PTAX.fullmatch(key)
    if achado is None or achado[1] not in MOEDAS:
        return None
    try:
        return achado[1], _para_data(achado[2])
    except _Recusado:
        return None


def _texto_cru(corpo: bytes) -> str:
    return corpo.decode("utf-8", errors="backslashreplace")


def _registros_ptax(corpo: bytes) -> list[Any] | None:
    try:
        dados = json.loads(corpo, parse_float=Decimal, parse_int=Decimal)
    except ValueError:
        return None
    registros = dados.get("value") if isinstance(dados, dict) else None
    return registros if isinstance(registros, list) else None


def transformar_ptax(objetos: Iterable[tuple[str, bytes]]) -> Resultado:
    """Junta os objetos de bcb/ptax/. Na mesma chave, vence o maior load_date e depois a maior key.

    Recebe pares de chave no S3 e corpo. Um objeto inaproveitável conta como uma linha lida.
    Nesta tabela vale `lidas = gravadas + rejeitadas + sobrepostas`.
    """
    com_origem = [(key, _origem_ptax(key), corpo) for key, corpo in objetos]
    # A ordem crescente faz o vencedor ser sempre o último a escrever.
    com_origem.sort(key=lambda obj: (obj[1][1] if obj[1] else date.min, obj[0]))

    vencedores: dict[tuple[str, str, str], tuple[tuple[Any, ...], tuple[Any, ...]]] = {}
    rejeicoes: list[dict[str, Any]] = []
    lidas = sobrepostas = 0
    for key, origem, corpo in com_origem:
        if origem is None:
            lidas += 1
            rejeicoes.append(_rejeicao(key, "caminho_invalido", _texto_cru(corpo)))
            continue
        registros = _registros_ptax(corpo)
        if registros is None:
            lidas += 1
            rejeicoes.append(_rejeicao(key, "json_invalido", _texto_cru(corpo)))
            continue

        moeda, load_date = origem
        vistas: set[tuple[str, str, str]] = set()
        for registro in registros:
            lidas += 1
            conteudo = _texto_json(registro)
            try:
                chave, instante, linha = _converter_registro(registro, moeda, load_date)
            except _Recusado as exc:
                rejeicoes.append(_rejeicao(key, exc.args[0], conteudo))
                continue
            if chave in vistas:
                rejeicoes.append(_rejeicao(key, "duplicata", conteudo))
                continue
            vistas.add(chave)
            if chave in vencedores:
                sobrepostas += 1
            vencedores[chave] = ((moeda, instante, chave[2], chave[1]), linha)

    em_ordem = sorted(vencedores.values(), key=lambda par: par[0])
    return Resultado([linha for _, linha in em_ordem], rejeicoes, lidas, sobrepostas)


# Parquet e catálogo


def _tipo_arrow(tipo: str) -> pa.DataType:
    simples = {
        "int": pa.int32(),
        "boolean": pa.bool_(),
        "string": pa.string(),
        "date": pa.date32(),
        "timestamp": pa.timestamp("ms"),
    }
    return simples[tipo] if tipo in simples else pa.decimal128(*_precisao_escala(tipo))


def parquet_em_bytes(linhas: list[tuple[Any, ...]], colunas: tuple[Coluna, ...]) -> bytes:
    arrays = [
        pa.array([linha[i] for linha in linhas], type=_tipo_arrow(coluna.tipo))
        for i, coluna in enumerate(colunas)
    ]
    schema = pa.schema(
        [pa.field(c.nome, _tipo_arrow(c.tipo), nullable=c.anulavel) for c in colunas]
    )
    saida = io.BytesIO()
    pq.write_table(pa.Table.from_arrays(arrays, schema=schema), saida, compression="snappy")
    return saida.getvalue()


def tabela_glue(destino: Destino, bucket: str, colunas: tuple[Coluna, ...]) -> dict[str, Any]:
    return {
        "Name": destino.tabela_glue,
        "TableType": "EXTERNAL_TABLE",
        "Parameters": {"classification": "parquet"},
        "PartitionKeys": [],
        "StorageDescriptor": {
            "Columns": [{"Name": coluna.nome, "Type": coluna.tipo} for coluna in colunas],
            "Location": f"s3://{bucket}/{destino.pasta}",
            "InputFormat": _ENTRADA_PARQUET,
            "OutputFormat": _SAIDA_PARQUET,
            "SerdeInfo": {"SerializationLibrary": _SERDE_PARQUET},
        },
    }


def _registrar_no_catalogo(glue: Any, banco: str, tabela: dict[str, Any]) -> None:
    try:
        glue.create_table(DatabaseName=banco, TableInput=tabela)
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "AlreadyExistsException":
            raise
        glue.update_table(DatabaseName=banco, TableInput=tabela)


# I/O e handler


def _excede_limite(rejeitadas: int, lidas: int) -> bool:
    return lidas == 0 or rejeitadas * 100 > lidas


def _ler_objeto(s3: Any, bucket: str, key: str) -> bytes:
    try:
        return s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "NoSuchKey":
            raise ErroPermanente(f"objeto de origem ausente: s3://{bucket}/{key}") from exc
        raise


def _ler_ptax(s3: Any, bucket: str) -> list[tuple[str, bytes]]:
    paginas = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=PREFIXO_PTAX)
    chaves = [objeto["Key"] for pagina in paginas for objeto in pagina.get("Contents", [])]
    if not chaves:
        raise ErroPermanente(f"objeto de origem ausente: s3://{bucket}/{PREFIXO_PTAX}")
    return [(key, _ler_objeto(s3, bucket, key)) for key in chaves]


def _publicar(
    s3: Any,
    resultado: Resultado,
    destino: Destino,
    colunas: tuple[Coluna, ...],
    bucket: str,
    banco: str,
) -> dict[str, Any]:
    rejeitadas = len(resultado.rejeicoes)
    if resultado.rejeicoes:
        corpo = "".join(json.dumps(item) + "\n" for item in resultado.rejeicoes)
        s3.put_object(Bucket=bucket, Key=destino.quarentena, Body=corpo.encode("utf-8"))
    else:
        s3.delete_object(Bucket=bucket, Key=destino.quarentena)

    if _excede_limite(rejeitadas, resultado.lidas):
        raise ErroPermanente(
            f"{destino.tabela_glue}: {rejeitadas} rejeitadas em {resultado.lidas} lidas"
        )

    s3.put_object(
        Bucket=bucket, Key=destino.key, Body=parquet_em_bytes(resultado.linhas, colunas)
    )
    _registrar_no_catalogo(boto3.client("glue"), banco, tabela_glue(destino, bucket, colunas))
    return {
        "tabela_glue": destino.tabela_glue,
        "bucket": bucket,
        "key": destino.key,
        "lidas": resultado.lidas,
        "gravadas": len(resultado.linhas),
        "rejeitadas": rejeitadas,
        "sobrepostas": resultado.sobrepostas,
    }


def _ambiente(nome: str) -> str:
    valor = os.environ.get(nome)
    if not valor:
        raise ErroPermanente(f"variável de ambiente {nome} ausente")
    return valor


def _contrato_do_evento(evento: dict[str, Any]) -> tuple[Tabela, date]:
    _recusar_campos_desconhecidos(evento, CAMPOS_TABELA)
    nome = evento.get("tabela")
    if not isinstance(nome, str) or nome not in CONTRATOS:
        raise ErroPermanente(f"tabela desconhecida: {nome!r}")
    if nome in TABELAS_SPARK:
        raise ErroPermanente(f"{nome} é processada pelo job Spark, não por esta Lambda")
    return CONTRATOS[nome], _data(evento, "load_date")


def handler(evento: Any, contexto: object = None) -> dict[str, Any]:
    if not isinstance(evento, dict):
        raise ErroPermanente(f"evento não é um objeto: {evento!r}")
    raw = _ambiente("BUCKET_RAW")
    silver = _ambiente("BUCKET_SILVER")
    banco = _ambiente("GLUE_DATABASE_SILVER")

    fonte = evento.get("fonte")
    if fonte == "adventureworks":
        tabela, load_date = _contrato_do_evento(evento)
        s3 = boto3.client("s3")
        corpo = _ler_objeto(s3, raw, chave_tabela(tabela.origem, load_date))
        resultado = transformar_tabela(corpo, tabela, load_date)
        destino = destino_tabela(tabela, load_date)
        return _publicar(s3, resultado, destino, tabela.colunas_silver, silver, banco)
    if fonte == "bcb_ptax":
        _recusar_campos_desconhecidos(evento, CAMPOS_PTAX)
        s3 = boto3.client("s3")
        resultado = transformar_ptax(_ler_ptax(s3, raw))
        return _publicar(s3, resultado, DESTINO_PTAX, COLUNAS_PTAX, silver, banco)
    raise ErroPermanente(f"fonte desconhecida: {fonte!r}")
