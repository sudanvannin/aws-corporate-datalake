"""Regras puras de valor e de linha da silver, comuns à Lambda e ao job Spark.

Este módulo roda nos executores do Spark: só pode depender da biblioteca padrão e dos contratos,
nunca de `boto3` ou `pyarrow`.
"""

import re
from collections.abc import Callable, Iterable, Iterator
from datetime import date, datetime, timezone
from decimal import Decimal
from functools import lru_cache
from typing import Any

from datalake.contratos import Coluna, Tabela

_INT_MAXIMO = 2**31 - 1
_INT_MINIMO = -(2**31)

# ASCII explícito: int() e Decimal() aceitariam outras formas, como "1_000" e dígitos árabes.
_INTEIRO = re.compile(r"-?[0-9]{1,10}")
_DECIMAL = re.compile(r"-?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)")
_DATA = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")
_TIMESTAMP = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2}) ([0-9]{2}):([0-9]{2}):([0-9]{2})")
_TIPO_DECIMAL = re.compile(r"decimal\((\d+),(\d+)\)")


class _Recusado(Exception):
    """Valor fora do contrato. O argumento é o código do motivo, sem o valor."""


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
    for campo, coluna in zip(campos, colunas, strict=True):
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


def _texto_cru(corpo: bytes) -> str:
    return corpo.decode("utf-8", errors="backslashreplace")


def dividir_linhas(corpo: bytes) -> list[bytes]:
    """Divide só por LF: str.splitlines cortaria também em separadores dentro de um campo."""
    brutas = corpo.split(b"\n")
    if not brutas[-1]:
        brutas.pop()
    return brutas


def converter_bruta(
    bruta: bytes, colunas: tuple[Coluna, ...]
) -> tuple[list[Any] | None, str | None, str]:
    """Devolve os valores, o motivo da recusa e o conteúdo. Valores ou motivo vem como None."""
    try:
        texto = bruta.decode("utf-8")
    except UnicodeDecodeError:
        return None, "utf8_invalido", _texto_cru(bruta)
    try:
        return _converter_linha(texto, colunas), None, texto
    except _Recusado as exc:
        return None, exc.args[0], texto


def posicoes_silver(tabela: Tabela) -> list[int]:
    return [i for i, coluna in enumerate(tabela.colunas) if coluna.na_silver]


def converter_particao(
    linhas: Iterable[tuple[int, bytes]], tabela: Tabela, load_date: date
) -> Iterator[tuple[Any, ...]]:
    """Converte uma partição do Spark em `(posicao, motivo, conteudo, *colunas_silver)`."""
    posicoes = posicoes_silver(tabela)
    sem_valores = (None,) * len(tabela.colunas_silver)
    for numero, bruta in linhas:
        valores, motivo, conteudo = converter_bruta(bruta, tabela.colunas)
        if valores is None:
            yield (numero, motivo, conteudo, *sem_valores)
            continue
        yield (numero, None, conteudo, *(_valor_spark(valores[i]) for i in posicoes), load_date)


def _valor_spark(valor: Any) -> Any:
    # O PySpark interpreta um datetime sem fuso no fuso do processo. Marcar UTC mantém o horário
    # do arquivo em qualquer máquina, sem nenhuma conversão.
    return valor.replace(tzinfo=timezone.utc) if isinstance(valor, datetime) else valor
