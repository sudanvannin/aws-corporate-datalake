"""Contratos das 23 tabelas do AdventureWorks e do PTAX, sem I/O.

Fonte: instawdb.sql, no commit fixado em datalake.fontes. As colunas estão na ordem do arquivo.
Cada coluna é declarada como `Origem:tipo`, seguida de `?` se for anulável e de `-` se não
entrar na silver. A nulabilidade das colunas calculadas segue o resultado real.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from datalake.fontes import TABELAS

COLUNA_LOAD_DATE = "_load_date"

# O ETL dessas duas tabelas é o job Spark: a Lambda não as processa.
TABELAS_SPARK = frozenset({"SalesOrderHeader", "SalesOrderDetail"})

_NOMES_RESERVADOS = {("SalesTerritory", "Group"): "territory_group"}
_TIPO = re.compile(r"int|boolean|string|timestamp|date|decimal\(\d+,\d+\)")
_DECLARACAO = re.compile(r"(?P<origem>\w+):(?P<tipo>[^?\-]+)(?P<anulavel>\?)?(?P<fora>-)?")
_FRONTEIRA = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


@dataclass(frozen=True)
class Coluna:
    origem: str
    nome: str
    tipo: str
    anulavel: bool = False
    na_silver: bool = True


@dataclass(frozen=True)
class Tabela:
    origem: str
    colunas: tuple[Coluna, ...]
    chave: tuple[str, ...]
    """Nomes na silver das colunas da chave natural."""

    @property
    def nome(self) -> str:
        return snake_case(self.origem)

    @property
    def dominio(self) -> str:
        return TABELAS[self.origem]

    @property
    def colunas_silver(self) -> tuple[Coluna, ...]:
        carga = Coluna(COLUNA_LOAD_DATE, COLUNA_LOAD_DATE, "date")
        return (*(coluna for coluna in self.colunas if coluna.na_silver), carga)


def snake_case(nome: str) -> str:
    """Mantém as siglas juntas: SalesOrderID vira sales_order_id e SalesYTD vira sales_ytd."""
    return _FRONTEIRA.sub("_", nome).lower()


def _coluna(tabela: str, declaracao: str) -> Coluna:
    achado = _DECLARACAO.fullmatch(declaracao)
    if achado is None or _TIPO.fullmatch(achado["tipo"]) is None:
        raise ValueError(f"coluna mal declarada em {tabela}: {declaracao}")
    origem = achado["origem"]
    return Coluna(
        origem=origem,
        nome=_NOMES_RESERVADOS.get((tabela, origem), snake_case(origem)),
        tipo=achado["tipo"],
        anulavel=achado["anulavel"] is not None,
        na_silver=achado["fora"] is None,
    )


def _tabela(origem: str, chave: str, colunas: str) -> Tabela:
    declaradas = tuple(_coluna(origem, declaracao) for declaracao in colunas.split())
    nomes = {coluna.origem: coluna.nome for coluna in declaradas}
    return Tabela(origem, declaradas, tuple(nomes[parte] for parte in chave.split()))


_DECLARACOES = (
    _tabela(
        "SalesOrderHeader",
        "SalesOrderID",
        """
        SalesOrderID:int RevisionNumber:int OrderDate:timestamp DueDate:timestamp
        ShipDate:timestamp? Status:int OnlineOrderFlag:boolean SalesOrderNumber:string
        PurchaseOrderNumber:string? AccountNumber:string? CustomerID:int SalesPersonID:int?
        TerritoryID:int? BillToAddressID:int ShipToAddressID:int ShipMethodID:int
        CreditCardID:int?- CreditCardApprovalCode:string?- CurrencyRateID:int?
        SubTotal:decimal(19,4) TaxAmt:decimal(19,4) Freight:decimal(19,4) TotalDue:decimal(19,4)
        Comment:string? rowguid:string- ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "SalesOrderDetail",
        "SalesOrderID SalesOrderDetailID",
        """
        SalesOrderID:int SalesOrderDetailID:int CarrierTrackingNumber:string? OrderQty:int
        ProductID:int SpecialOfferID:int UnitPrice:decimal(19,4) UnitPriceDiscount:decimal(19,4)
        LineTotal:decimal(38,6) rowguid:string- ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "Customer",
        "CustomerID",
        """
        CustomerID:int PersonID:int? StoreID:int? TerritoryID:int? AccountNumber:string
        rowguid:string- ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "SalesTerritory",
        "TerritoryID",
        """
        TerritoryID:int Name:string CountryRegionCode:string Group:string SalesYTD:decimal(19,4)
        SalesLastYear:decimal(19,4) CostYTD:decimal(19,4) CostLastYear:decimal(19,4)
        rowguid:string- ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "SpecialOffer",
        "SpecialOfferID",
        """
        SpecialOfferID:int Description:string DiscountPct:decimal(10,4) Type:string Category:string
        StartDate:timestamp EndDate:timestamp MinQty:int MaxQty:int? rowguid:string-
        ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "SalesPerson",
        "BusinessEntityID",
        """
        BusinessEntityID:int TerritoryID:int? SalesQuota:decimal(19,4)? Bonus:decimal(19,4)
        CommissionPct:decimal(10,4) SalesYTD:decimal(19,4) SalesLastYear:decimal(19,4)
        rowguid:string- ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "PurchaseOrderHeader",
        "PurchaseOrderID",
        """
        PurchaseOrderID:int RevisionNumber:int Status:int EmployeeID:int VendorID:int
        ShipMethodID:int OrderDate:timestamp ShipDate:timestamp? SubTotal:decimal(19,4)
        TaxAmt:decimal(19,4) Freight:decimal(19,4) TotalDue:decimal(19,4) ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "PurchaseOrderDetail",
        "PurchaseOrderID PurchaseOrderDetailID",
        """
        PurchaseOrderID:int PurchaseOrderDetailID:int DueDate:timestamp OrderQty:int ProductID:int
        UnitPrice:decimal(19,4) LineTotal:decimal(19,4) ReceivedQty:decimal(8,2)
        RejectedQty:decimal(8,2) StockedQty:decimal(9,2) ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "Vendor",
        "BusinessEntityID",
        """
        BusinessEntityID:int AccountNumber:string Name:string CreditRating:int
        PreferredVendorStatus:boolean ActiveFlag:boolean PurchasingWebServiceURL:string?
        ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "ShipMethod",
        "ShipMethodID",
        """
        ShipMethodID:int Name:string ShipBase:decimal(19,4) ShipRate:decimal(19,4) rowguid:string-
        ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "Product",
        "ProductID",
        """
        ProductID:int Name:string ProductNumber:string MakeFlag:boolean FinishedGoodsFlag:boolean
        Color:string? SafetyStockLevel:int ReorderPoint:int StandardCost:decimal(19,4)
        ListPrice:decimal(19,4) Size:string? SizeUnitMeasureCode:string?
        WeightUnitMeasureCode:string? Weight:decimal(8,2)? DaysToManufacture:int ProductLine:string?
        Class:string? Style:string? ProductSubcategoryID:int? ProductModelID:int?
        SellStartDate:timestamp SellEndDate:timestamp? DiscontinuedDate:timestamp? rowguid:string-
        ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "ProductSubcategory",
        "ProductSubcategoryID",
        """
        ProductSubcategoryID:int ProductCategoryID:int Name:string rowguid:string-
        ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "ProductCategory",
        "ProductCategoryID",
        "ProductCategoryID:int Name:string rowguid:string- ModifiedDate:timestamp",
    ),
    _tabela(
        "WorkOrder",
        "WorkOrderID",
        """
        WorkOrderID:int ProductID:int OrderQty:int StockedQty:int ScrappedQty:int
        StartDate:timestamp EndDate:timestamp? DueDate:timestamp ScrapReasonID:int?
        ModifiedDate:timestamp
        """,
    ),
    _tabela("ScrapReason", "ScrapReasonID", "ScrapReasonID:int Name:string ModifiedDate:timestamp"),
    _tabela(
        "Employee",
        "BusinessEntityID",
        """
        BusinessEntityID:int NationalIDNumber:string- LoginID:string- OrganizationNode:string?
        OrganizationLevel:int? JobTitle:string BirthDate:date- MaritalStatus:string- Gender:string
        HireDate:date SalariedFlag:boolean VacationHours:int SickLeaveHours:int CurrentFlag:boolean
        rowguid:string- ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "Department",
        "DepartmentID",
        "DepartmentID:int Name:string GroupName:string ModifiedDate:timestamp",
    ),
    _tabela(
        "EmployeeDepartmentHistory",
        "BusinessEntityID StartDate DepartmentID ShiftID",
        """
        BusinessEntityID:int DepartmentID:int ShiftID:int StartDate:date EndDate:date?
        ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "EmployeePayHistory",
        "BusinessEntityID RateChangeDate",
        """
        BusinessEntityID:int RateChangeDate:timestamp Rate:decimal(19,4) PayFrequency:int
        ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "Shift",
        "ShiftID",
        "ShiftID:int Name:string StartTime:string EndTime:string ModifiedDate:timestamp",
    ),
    _tabela(
        "Currency",
        "CurrencyCode",
        "CurrencyCode:string Name:string ModifiedDate:timestamp",
    ),
    _tabela(
        "CurrencyRate",
        "CurrencyRateID",
        """
        CurrencyRateID:int CurrencyRateDate:timestamp FromCurrencyCode:string ToCurrencyCode:string
        AverageRate:decimal(19,4) EndOfDayRate:decimal(19,4) ModifiedDate:timestamp
        """,
    ),
    _tabela(
        "SalesTaxRate",
        "SalesTaxRateID",
        """
        SalesTaxRateID:int StateProvinceID:int TaxType:int TaxRate:decimal(10,4) Name:string
        rowguid:string- ModifiedDate:timestamp
        """,
    ),
)

CONTRATOS: Mapping[str, Tabela] = MappingProxyType({t.origem: t for t in _DECLARACOES})

COLUNAS_PTAX: tuple[Coluna, ...] = (
    Coluna("moeda=", "moeda", "string"),
    Coluna("dataHoraCotacao", "data_hora_cotacao", "timestamp"),
    Coluna("dataHoraCotacao", "data_cotacao", "date"),
    Coluna("tipoBoletim", "tipo_boletim", "string"),
    Coluna("cotacaoCompra", "cotacao_compra", "decimal(13,5)"),
    Coluna("cotacaoVenda", "cotacao_venda", "decimal(13,5)"),
    Coluna("paridadeCompra", "paridade_compra", "decimal(13,5)"),
    Coluna("paridadeVenda", "paridade_venda", "decimal(13,5)"),
    Coluna("load_date=", COLUNA_LOAD_DATE, "date"),
)
