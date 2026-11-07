import re
from datetime import date

import pytest

from datalake.contratos import (
    COLUNAS_PTAX,
    CONTRATOS,
    TABELAS_SPARK,
    Coluna,
    _coluna,
    snake_case,
)
from datalake.fontes import TABELAS, chave_tabela

# Palavras reservadas de DDL e de DML na documentação do Athena.
RESERVADAS_ATHENA = frozenset(
    """
    all alter and array as authorization between bigint binary boolean both by case cashe cast
    char column conf constraint commit create cross cube current current_catalog current_date
    current_path current_schema current_time current_timestamp current_user cursor database date
    dayofweek deallocate decimal delete describe distinct div double drop else end escape except
    exchange execute exists extended external extract false fetch first float floor following for
    foreign from full function grant group grouping having if import in inner insert int integer
    intersect interval into is join json_array json_exists json_object json_query json_table
    json_value last lateral left less like listagg local localtime localtimestamp macro map more
    natural next none normalize not null numeric of on only or order out outer over partialscan
    partition percent preceding precision prepare preserve primary procedure range reads recursive
    reduce references regexp revoke right rlike rollback rollup row rows select set skip smallint
    start table tablesample then time timestamp to transform trigger trim true truncate uescape
    unbounded union uniquejoin unnest update user using utc_timestamp values varchar views when
    where window with
    """.split()
)
TIPO_VALIDO = re.compile(r"int|boolean|string|timestamp|date|decimal\(\d+,\d+\)")

todas = pytest.mark.parametrize("tabela", CONTRATOS.values(), ids=CONTRATOS.keys())


def nomes_silver(tabela):
    return [coluna.nome for coluna in tabela.colunas_silver]


def test_contrato_cobre_as_23_tabelas_da_ingestao():
    assert set(CONTRATOS) == set(TABELAS)
    assert len(CONTRATOS) == 23


def test_tabelas_do_spark():
    assert TABELAS_SPARK == {"SalesOrderHeader", "SalesOrderDetail"}


@pytest.mark.parametrize(
    ("origem", "nome"),
    [
        ("SalesOrderID", "sales_order_id"),
        ("NationalIDNumber", "national_id_number"),
        ("SalesYTD", "sales_ytd"),
        ("CostLastYear", "cost_last_year"),
        ("PurchasingWebServiceURL", "purchasing_web_service_url"),
        ("rowguid", "rowguid"),
        ("Name", "name"),
    ],
)
def test_snake_case_mantem_as_siglas_juntas(origem, nome):
    assert snake_case(origem) == nome


@todas
def test_nome_da_tabela_e_o_mesmo_do_caminho_na_raw(tabela):
    assert f"/{tabela.nome}/" in chave_tabela(tabela.origem, date(2026, 11, 7))


@todas
def test_nomes_na_silver_sao_validos_e_unicos(tabela):
    nomes = nomes_silver(tabela)
    assert len(nomes) == len(set(nomes))
    assert not set(nomes) & RESERVADAS_ATHENA
    assert all(re.fullmatch(r"_?[a-z][a-z0-9_]*", nome) for nome in nomes)


@todas
def test_tipos_sao_os_do_contrato(tabela):
    assert all(TIPO_VALIDO.fullmatch(coluna.tipo) for coluna in tabela.colunas)


@todas
def test_chave_natural_existe_nao_e_anulavel_e_entra_na_silver(tabela):
    por_nome = {coluna.nome: coluna for coluna in tabela.colunas}
    assert tabela.chave
    for nome in tabela.chave:
        assert not por_nome[nome].anulavel
        assert por_nome[nome].na_silver


@todas
def test_load_date_e_a_ultima_coluna_e_nao_e_anulavel(tabela):
    ultima = tabela.colunas_silver[-1]
    assert (ultima.nome, ultima.tipo, ultima.anulavel) == ("_load_date", "date", False)


@todas
def test_rowguid_nunca_entra_na_silver(tabela):
    assert "rowguid" not in nomes_silver(tabela)


def test_colunas_fora_da_silver_sao_exatamente_as_da_tarefa():
    fora = {
        tabela.origem: [
            coluna.origem
            for coluna in tabela.colunas
            if not coluna.na_silver and coluna.origem != "rowguid"
        ]
        for tabela in CONTRATOS.values()
    }
    assert {nome: colunas for nome, colunas in fora.items() if colunas} == {
        "Employee": ["NationalIDNumber", "LoginID", "BirthDate", "MaritalStatus"],
        "SalesOrderHeader": ["CreditCardID", "CreditCardApprovalCode"],
    }


def test_group_vira_territory_group():
    nomes = nomes_silver(CONTRATOS["SalesTerritory"])
    assert "territory_group" in nomes
    assert "group" not in nomes


def test_employee_tem_chave_e_colunas_da_silver():
    assert nomes_silver(CONTRATOS["Employee"]) == [
        "business_entity_id",
        "organization_node",
        "organization_level",
        "job_title",
        "gender",
        "hire_date",
        "salaried_flag",
        "vacation_hours",
        "sick_leave_hours",
        "current_flag",
        "modified_date",
        "_load_date",
    ]


def test_chave_composta_segue_a_ordem_da_chave_primaria():
    assert CONTRATOS["EmployeeDepartmentHistory"].chave == (
        "business_entity_id",
        "start_date",
        "department_id",
        "shift_id",
    )


def test_line_total_das_vendas_e_decimal_38_6():
    colunas = {coluna.nome: coluna for coluna in CONTRATOS["SalesOrderDetail"].colunas}
    assert colunas["line_total"].tipo == "decimal(38,6)"
    assert not colunas["line_total"].anulavel


def test_coluna_calculada_anulavel_na_employee():
    colunas = {coluna.nome: coluna for coluna in CONTRATOS["Employee"].colunas}
    assert colunas["organization_level"].anulavel


def test_contrato_do_ptax():
    assert [(c.nome, c.tipo, c.anulavel) for c in COLUNAS_PTAX] == [
        ("moeda", "string", False),
        ("data_hora_cotacao", "timestamp", False),
        ("data_cotacao", "date", False),
        ("tipo_boletim", "string", False),
        ("cotacao_compra", "decimal(13,5)", False),
        ("cotacao_venda", "decimal(13,5)", False),
        ("paridade_compra", "decimal(13,5)", False),
        ("paridade_venda", "decimal(13,5)", False),
        ("_load_date", "date", False),
    ]


@pytest.mark.parametrize(
    ("declaracao", "esperada"),
    [
        ("Rate:int", Coluna("Rate", "rate", "int")),
        ("Rate:decimal(19,4)?", Coluna("Rate", "rate", "decimal(19,4)", anulavel=True)),
        ("Rate:int-", Coluna("Rate", "rate", "int", na_silver=False)),
        ("Rate:int?-", Coluna("Rate", "rate", "int", anulavel=True, na_silver=False)),
    ],
)
def test_declaracao_de_coluna(declaracao, esperada):
    assert _coluna("T", declaracao) == esperada


@pytest.mark.parametrize("declaracao", ["Rate", "Rate:money", "Rate:int?x", "Rate:", ":int"])
def test_declaracao_mal_formada_e_recusada(declaracao):
    with pytest.raises(ValueError, match="mal declarada"):
        _coluna("T", declaracao)
