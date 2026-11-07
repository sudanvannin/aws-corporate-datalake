"""Catálogo das origens da ingestão e regras de URL e de caminho na raw, sem I/O.

O domínio de cada tabela é um conceito da gold: não entra em nome nem caminho da raw ou da silver.
"""

import re
from collections.abc import Mapping
from datetime import date
from types import MappingProxyType

COMMIT_ADVENTUREWORKS = "1346b94fab23bfa7edfdb32afae52282ddc3bfaa"

_BASE_ADVENTUREWORKS = (
    "https://raw.githubusercontent.com/microsoft/sql-server-samples/"
    f"{COMMIT_ADVENTUREWORKS}/samples/databases/adventure-works/oltp-install-script"
)
_BASE_PTAX = (
    "https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
    "CotacaoMoedaPeriodo(moeda=@moeda,dataInicial=@dataInicial,dataFinalCotacao=@dataFinalCotacao)"
)

TABELAS: Mapping[str, str] = MappingProxyType(
    {
        "SalesOrderHeader": "vendas",
        "SalesOrderDetail": "vendas",
        "Customer": "vendas",
        "SalesTerritory": "vendas",
        "SpecialOffer": "vendas",
        "SalesPerson": "vendas",
        "PurchaseOrderHeader": "compras",
        "PurchaseOrderDetail": "compras",
        "Vendor": "compras",
        "ShipMethod": "compras",
        "Product": "producao",
        "ProductSubcategory": "producao",
        "ProductCategory": "producao",
        "WorkOrder": "producao",
        "ScrapReason": "producao",
        "Employee": "rh",
        "Department": "rh",
        "EmployeeDepartmentHistory": "rh",
        "EmployeePayHistory": "rh",
        "Shift": "rh",
        "Currency": "financas",
        "CurrencyRate": "financas",
        "SalesTaxRate": "financas",
    }
)

MOEDAS = frozenset({"USD", "EUR"})


def _snake_case(tabela: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", tabela).lower()


def _data_ptax(data: date) -> str:
    return f"{data.month:02d}-{data.day:02d}-{data.year:04d}"


def url_tabela(tabela: str) -> str:
    return f"{_BASE_ADVENTUREWORKS}/{tabela}.csv"


def url_ptax(moeda: str, inicio: date, fim: date) -> str:
    # O urllib envia ', @ e $ como estão, e a API do BCB os aceita assim.
    return (
        f"{_BASE_PTAX}?@moeda='{moeda}'"
        f"&@dataInicial='{_data_ptax(inicio)}'"
        f"&@dataFinalCotacao='{_data_ptax(fim)}'"
        "&$format=json"
    )


def chave_tabela(tabela: str, load_date: date) -> str:
    # Tabela fora do catálogo é erro de contrato, como antes de o domínio sair do caminho.
    if tabela not in TABELAS:
        raise KeyError(tabela)
    return f"adventureworks/{_snake_case(tabela)}/load_date={load_date.isoformat()}/{tabela}.csv"


def chave_ptax(moeda: str, load_date: date, inicio: date, fim: date) -> str:
    return (
        f"bcb/ptax/moeda={moeda}/load_date={load_date.isoformat()}/"
        f"cotacoes_{inicio.isoformat()}_{fim.isoformat()}.json"
    )
