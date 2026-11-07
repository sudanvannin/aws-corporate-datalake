"""Lambda que copia uma tabela do AdventureWorks ou as cotações PTAX para a raw.

As novas tentativas são da Step Functions, que decide pelo nome das exceções abaixo.
"""

import hashlib
import json
import os
from datetime import date, timedelta
from http.client import HTTPException
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import boto3

from datalake.fontes import MOEDAS, TABELAS, chave_ptax, chave_tabela, url_ptax, url_tabela

TIMEOUT_SEGUNDOS = 30
JANELA_PADRAO_DIAS = 30
USER_AGENT = "datalake-ingestao/1.0"
CAMPOS_TABELA = frozenset({"fonte", "tabela", "load_date"})
CAMPOS_PTAX = frozenset({"fonte", "moeda", "load_date", "data_inicial", "data_final"})


class ErroTransitorio(Exception):
    """Timeout, falha de rede, HTTP 429 ou 5xx: vale tentar de novo."""


class ErroPermanente(Exception):
    """Evento inválido, outro HTTP 4xx ou corpo inaceitável: repetir não resolve."""


def _data(evento: dict[str, Any], campo: str) -> date:
    valor = evento.get(campo)
    try:
        data = date.fromisoformat(valor)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ErroPermanente(f"{campo} inválido: {valor!r}") from exc
    # fromisoformat também aceita formas como 20261107 e 2026-W45-6.
    if data.isoformat() != valor:
        raise ErroPermanente(f"{campo} inválido: {valor!r}")
    return data


def _janela(evento: dict[str, Any], load_date: date) -> tuple[date, date]:
    tem_inicial = "data_inicial" in evento
    if tem_inicial != ("data_final" in evento):
        raise ErroPermanente("data_inicial e data_final vêm juntas ou nenhuma vem")
    if not tem_inicial:
        try:
            return load_date - timedelta(days=JANELA_PADRAO_DIAS), load_date
        except OverflowError as exc:
            raise ErroPermanente(f"load_date sem janela possível: {load_date}") from exc
    inicio, fim = _data(evento, "data_inicial"), _data(evento, "data_final")
    if inicio > fim:
        raise ErroPermanente(f"data_inicial maior que data_final: {inicio} > {fim}")
    return inicio, fim


def _recusar_campos_desconhecidos(evento: dict[str, Any], aceitos: frozenset[str]) -> None:
    desconhecidos = evento.keys() - aceitos
    if desconhecidos:
        raise ErroPermanente(f"campo desconhecido no evento: {sorted(desconhecidos, key=str)}")


def _origem_e_destino(evento: dict[str, Any], load_date: date) -> tuple[str, str, str]:
    """Valida o evento e devolve a chave de origem, a URL e a chave no S3."""
    fonte = evento.get("fonte")
    if fonte == "adventureworks":
        _recusar_campos_desconhecidos(evento, CAMPOS_TABELA)
        tabela = evento.get("tabela")
        if not isinstance(tabela, str) or tabela not in TABELAS:
            raise ErroPermanente(f"tabela desconhecida: {tabela!r}")
        return tabela, url_tabela(tabela), chave_tabela(tabela, load_date)
    if fonte == "bcb_ptax":
        _recusar_campos_desconhecidos(evento, CAMPOS_PTAX)
        moeda = evento.get("moeda")
        if not isinstance(moeda, str) or moeda not in MOEDAS:
            raise ErroPermanente(f"moeda desconhecida: {moeda!r}")
        inicio, fim = _janela(evento, load_date)
        return moeda, url_ptax(moeda, inicio, fim), chave_ptax(moeda, load_date, inicio, fim)
    raise ErroPermanente(f"fonte desconhecida: {fonte!r}")


def _baixar(url: str) -> bytes:
    pedido = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(pedido, timeout=TIMEOUT_SEGUNDOS) as resposta:
            return resposta.read()
    except HTTPError as exc:
        exc.close()
        if exc.code == 429 or 500 <= exc.code <= 599:
            raise ErroTransitorio(f"HTTP {exc.code} em {url}") from exc
        raise ErroPermanente(f"HTTP {exc.code} em {url}") from exc
    # IncompleteRead, de corpo truncado, é HTTPException e não OSError.
    except (OSError, HTTPException) as exc:
        raise ErroTransitorio(f"falha de rede em {url}: {exc!r}") from exc


def _validar_ptax(corpo: bytes) -> None:
    try:
        dados = json.loads(corpo)
    except ValueError as exc:
        raise ErroPermanente("resposta do PTAX não é JSON") from exc
    if not isinstance(dados, dict) or not isinstance(dados.get("value"), list):
        raise ErroPermanente("resposta do PTAX não tem a lista value")


def handler(evento: Any, contexto: object = None) -> dict[str, Any]:
    if not isinstance(evento, dict):
        raise ErroPermanente(f"evento não é um objeto: {evento!r}")
    bucket = os.environ.get("BUCKET_RAW")
    if not bucket:
        raise ErroPermanente("variável de ambiente BUCKET_RAW ausente")

    load_date = _data(evento, "load_date")
    chave_origem, url, key = _origem_e_destino(evento, load_date)

    corpo = _baixar(url)
    if not corpo.strip():
        raise ErroPermanente(f"corpo vazio em {url}")
    if evento["fonte"] == "bcb_ptax":
        _validar_ptax(corpo)

    sha256 = hashlib.sha256(corpo).hexdigest()
    boto3.client("s3").put_object(
        Bucket=bucket,
        Key=key,
        Body=corpo,
        Metadata={"origem-url": url, "sha256": sha256},
    )
    return {
        "fonte": evento["fonte"],
        "chave_origem": chave_origem,
        "load_date": load_date.isoformat(),
        "bucket": bucket,
        "key": key,
        "bytes": len(corpo),
        "sha256": sha256,
    }
