from datetime import date

import pytest

from datalake.fontes import MOEDAS, TABELAS, chave_ptax, chave_tabela, url_ptax, url_tabela

DOMINIOS = {
    "vendas": {
        "SalesOrderHeader",
        "SalesOrderDetail",
        "Customer",
        "SalesTerritory",
        "SpecialOffer",
        "SalesPerson",
    },
    "compras": {"PurchaseOrderHeader", "PurchaseOrderDetail", "Vendor", "ShipMethod"},
    "producao": {"Product", "ProductSubcategory", "ProductCategory", "WorkOrder", "ScrapReason"},
    "rh": {"Employee", "Department", "EmployeeDepartmentHistory", "EmployeePayHistory", "Shift"},
    "financas": {"Currency", "CurrencyRate", "SalesTaxRate"},
}

PASTAS = {
    "SalesOrderHeader": "sales_order_header",
    "SalesOrderDetail": "sales_order_detail",
    "Customer": "customer",
    "SalesTerritory": "sales_territory",
    "SpecialOffer": "special_offer",
    "SalesPerson": "sales_person",
    "PurchaseOrderHeader": "purchase_order_header",
    "PurchaseOrderDetail": "purchase_order_detail",
    "Vendor": "vendor",
    "ShipMethod": "ship_method",
    "Product": "product",
    "ProductSubcategory": "product_subcategory",
    "ProductCategory": "product_category",
    "WorkOrder": "work_order",
    "ScrapReason": "scrap_reason",
    "Employee": "employee",
    "Department": "department",
    "EmployeeDepartmentHistory": "employee_department_history",
    "EmployeePayHistory": "employee_pay_history",
    "Shift": "shift",
    "Currency": "currency",
    "CurrencyRate": "currency_rate",
    "SalesTaxRate": "sales_tax_rate",
}


def test_mapeamento_tem_exatamente_as_23_tabelas_do_contrato():
    esperado = {tabela: dominio for dominio, nomes in DOMINIOS.items() for tabela in nomes}

    assert len(esperado) == 23
    assert dict(TABELAS) == esperado


def test_mapeamento_e_imutavel():
    with pytest.raises(TypeError):
        TABELAS["Person"] = "rh"  # type: ignore[index]


def test_moedas_aceitas():
    assert MOEDAS == {"USD", "EUR"}


@pytest.mark.parametrize("tabela", sorted(TABELAS))
def test_url_da_tabela_usa_o_commit_fixado(tabela):
    assert url_tabela(tabela) == (
        "https://raw.githubusercontent.com/microsoft/sql-server-samples/"
        "1346b94fab23bfa7edfdb32afae52282ddc3bfaa/"
        f"samples/databases/adventure-works/oltp-install-script/{tabela}.csv"
    )


@pytest.mark.parametrize("tabela", sorted(TABELAS))
def test_chave_da_tabela(tabela):
    assert chave_tabela(tabela, date(2026, 11, 7)) == (
        f"adventureworks/{PASTAS[tabela]}/load_date=2026-11-07/{tabela}.csv"
    )


def test_chave_de_tabela_fora_do_catalogo_e_erro():
    with pytest.raises(KeyError):
        chave_tabela("Person", date(2026, 11, 7))


def test_url_ptax_usa_datas_em_mes_dia_ano():
    assert url_ptax("EUR", date(2026, 1, 2), date(2026, 3, 31)) == (
        "https://olinda.bcb.gov.br/olinda/servico/PTAX/versao/v1/odata/"
        "CotacaoMoedaPeriodo(moeda=@moeda,dataInicial=@dataInicial,"
        "dataFinalCotacao=@dataFinalCotacao)"
        "?@moeda='EUR'&@dataInicial='01-02-2026'&@dataFinalCotacao='03-31-2026'&$format=json"
    )


def test_chave_ptax_leva_a_janela_em_ano_mes_dia():
    assert chave_ptax("USD", date(2026, 11, 7), date(2026, 1, 2), date(2026, 3, 31)) == (
        "bcb/ptax/moeda=USD/load_date=2026-11-07/cotacoes_2026-01-02_2026-03-31.json"
    )
