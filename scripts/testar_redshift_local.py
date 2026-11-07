"""Valida o SQL da demonstração no Redshift e o roda em DuckDB. Nada aqui chega à AWS.

Roda com o .venv-dbt. A gold local é ligada em somente leitura a um banco em memória.
"""

from __future__ import annotations

import logging
import re
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import sqlglot
from sqlglot import exp

RAIZ = Path(__file__).resolve().parent.parent
PASTA_SQL = RAIZ / "scripts" / "redshift"
GOLD_LOCAL = RAIZ / "data" / "dbt-local.duckdb"

LINHAS_ESPERADAS = 121317
TOTAL_ESPERADO = Decimal("588918697.22")

# O sqlglot não conhece este comando e o guarda sem validar, então o texto é conferido aqui.
EXTERNAL_SCHEMA = (
    "create external schema if not exists gold_externo from data catalog "
    "database 'corp_datalake_gold' iam_role default"
)
# Tabela: distkey e sortkey (None nas de diststyle all) e as chaves que precisam ser selecionadas.
TABELAS: dict[str, tuple[str | None, str | None, tuple[str, ...]]] = {
    "fct_vendas": (
        "product_id",
        "data_pedido",
        ("sales_order_id", "sales_order_detail_id", "data_pedido", "territory_id", "product_id"),
    ),
    "dim_produto": (None, None, ("product_id",)),
    "dim_territorio": (None, None, ("territory_id",)),
    "dim_data": (None, None, ("data",)),
}
NUMERO_DE_CONSULTAS = 5


class ContratoQuebrado(Exception):
    """O SQL não segue o contrato da tarefa 0011."""


@dataclass(frozen=True)
class TabelaDaCarga:
    nome: str
    colunas: tuple[str, ...]
    select: exp.Select


def dividir_comandos(texto: str, arquivo: str = "sql") -> list[str]:
    """Divide por `;`, a mesma regra do executor, e recusa o que quebraria essa divisão."""
    codigo = []
    for numero, linha in enumerate(texto.splitlines(), start=1):
        limpa = linha.strip()
        if limpa.startswith("--"):
            if ";" in limpa:
                raise ContratoQuebrado(f"{arquivo}:{numero}: `;` em comentário")
            continue
        if "--" in limpa or "/*" in limpa:
            raise ContratoQuebrado(f"{arquivo}:{numero}: comentário depois de código")
        codigo.append(linha)
    partes = "\n".join(codigo).split(";")
    if partes[-1].strip():
        raise ContratoQuebrado(f"{arquivo}: há texto sem `;` no fim do arquivo")
    comandos = [parte.strip() for parte in partes[:-1]]
    if not all(comandos):
        raise ContratoQuebrado(f"{arquivo}: comando vazio")
    for comando in comandos:
        if comando.count("'") % 2:
            raise ContratoQuebrado(f"{arquivo}: `;` dentro de texto: {comando}")
    return comandos


def _exigir(condicao: bool, mensagem: str) -> None:
    if not condicao:
        raise ContratoQuebrado(mensagem)


def _analisar(comando: str) -> exp.Expression:
    """Sintaxe que o sqlglot não conhece vira Command, sem erro: isso conta como inválido."""
    try:
        arvore = sqlglot.parse_one(
            comando, dialect="redshift", error_level=sqlglot.ErrorLevel.RAISE
        )
    except sqlglot.errors.SqlglotError as exc:
        raise ContratoQuebrado(f"sintaxe inválida em: {comando}\n{exc}") from exc
    _exigir(not isinstance(arvore, exp.Command), f"sintaxe não reconhecida: {comando}")
    return arvore


def _propriedade(create: exp.Create, tipo: type[exp.Expression], nome: str) -> str:
    propriedades = create.args["properties"].expressions if create.args.get("properties") else []
    achada = next((p for p in propriedades if isinstance(p, tipo)), None)
    _exigir(achada is not None, f"demo.{nome}: falta {tipo.__name__}")
    # Em SortKeyProperty, é uma lista de colunas.
    valor = achada.this if isinstance(achada.this, list) else [achada.this]
    return ",".join(item.name for item in valor)


def _analisar_create(comando: str, nome: str) -> TabelaDaCarga:
    create = _analisar(comando)
    _exigir(
        isinstance(create, exp.Create)
        and create.kind == "TABLE"
        and create.this.db == "demo"
        and create.this.name == nome,
        f"esperava o CTAS de demo.{nome}: {comando}",
    )
    select = create.expression
    _exigir(isinstance(select, exp.Select), f"demo.{nome} precisa de CTAS com select")
    origem = select.args["from_"].this
    _exigir(
        isinstance(origem, exp.Table)
        and origem.db == "gold_externo"
        and origem.name == nome
        and not select.args.get("joins"),
        f"demo.{nome} precisa vir só de gold_externo.{nome}",
    )
    # exp.Column com Star cobre `t.*`, e `*` sozinho é exp.Star, recusado pelo isinstance.
    _exigir(
        all(
            isinstance(coluna, exp.Column) and not coluna.is_star and not coluna.table
            for coluna in select.expressions
        ),
        f"demo.{nome} precisa selecionar colunas pelo nome, sem * e sem expressões",
    )
    colunas = tuple(coluna.name for coluna in select.expressions)

    distkey, sortkey, chaves = TABELAS[nome]
    if distkey:
        real = _propriedade(create, exp.DistKeyProperty, nome)
        _exigir(real == distkey, f"demo.{nome}: distkey {real}, e não {distkey}")
        real = _propriedade(create, exp.SortKeyProperty, nome)
        _exigir(real == sortkey, f"demo.{nome}: sortkey {real}, e não {sortkey}")
    else:
        real = _propriedade(create, exp.DistStyleProperty, nome)
        _exigir(real.lower() == "all", f"demo.{nome}: diststyle {real}, e não all")
    faltando = set(chaves) - set(colunas)
    _exigir(not faltando, f"demo.{nome}: faltam as chaves {sorted(faltando)}")
    return TabelaDaCarga(nome, colunas, select)


def validar_carga(comandos: list[str]) -> list[TabelaDaCarga]:
    _exigir(len(comandos) == 2 + 2 * len(TABELAS), f"carga.sql: {len(comandos)} comandos")
    _exigir(
        re.sub(r"\s+", " ", comandos[0]).lower() == EXTERNAL_SCHEMA,
        f"carga.sql: o primeiro comando deveria ser: {EXTERNAL_SCHEMA}",
    )
    schema = _analisar(comandos[1])
    _exigir(
        isinstance(schema, exp.Create)
        and schema.kind == "SCHEMA"
        and bool(schema.args.get("exists"))
        and schema.this.db == "demo",
        "carga.sql: o segundo comando deveria ser create schema if not exists demo",
    )
    tabelas = []
    restantes = comandos[2:]
    for indice, nome in enumerate(TABELAS):
        drop = _analisar(restantes[2 * indice])
        _exigir(
            isinstance(drop, exp.Drop)
            and drop.kind == "TABLE"
            and bool(drop.args.get("exists"))
            and [(tabela.db, tabela.name) for tabela in drop.find_all(exp.Table)]
            == [("demo", nome)],
            f"carga.sql: esperava drop table if exists demo.{nome}",
        )
        tabelas.append(_analisar_create(restantes[2 * indice + 1], nome))
    return tabelas


def validar_consultas(comandos: list[str], tabelas: list[TabelaDaCarga]) -> None:
    _exigir(len(comandos) == NUMERO_DE_CONSULTAS, f"consultas.sql: {len(comandos)} comandos")
    usadas: set[str] = set()
    for comando in comandos:
        arvore = _analisar(comando)
        _exigir(isinstance(arvore, exp.Select), f"consultas.sql: só leitura: {comando}")
        for tabela in arvore.find_all(exp.Table):
            _exigir(tabela.db == "demo", f"consultas.sql: só o schema demo: {tabela.sql()}")
        usadas |= {coluna.name for coluna in arvore.find_all(exp.Column)}
    for tabela in tabelas:
        sobrando = set(tabela.colunas) - usadas - set(TABELAS[tabela.nome][2])
        _exigir(not sobrando, f"demo.{tabela.nome}: colunas sem uso: {sorted(sobrando)}")


def validar_colunas_na_gold(
    conexao: duckdb.DuckDBPyConnection, tabelas: list[TabelaDaCarga]
) -> None:
    for tabela in tabelas:
        reais = {
            linha[0]
            for linha in conexao.execute(
                "select column_name from information_schema.columns "
                "where table_catalog = 'gold_local' and table_schema = 'gold' and table_name = ?",
                [tabela.nome],
            ).fetchall()
        }
        _exigir(bool(reais), f"gold.{tabela.nome} não existe na gold local")
        fora = set(tabela.colunas) - reais
        _exigir(not fora, f"demo.{tabela.nome}: colunas fora da gold: {sorted(fora)}")


def criar_demo(conexao: duckdb.DuckDBPyConnection, tabelas: list[TabelaDaCarga]) -> None:
    """As mesmas colunas da carga, com a origem trocada e sem as cláusulas do Redshift."""
    conexao.execute("create schema demo")
    for tabela in tabelas:
        select = tabela.select.copy()
        origem = select.args["from_"].this
        origem.set("catalog", exp.to_identifier("gold_local"))
        origem.set("db", exp.to_identifier("gold"))
        conexao.execute(f"create table demo.{tabela.nome} as {select.sql(dialect='duckdb')}")


def conferir_totais(resultados: list[list[tuple[Any, ...]]]) -> tuple[int, Decimal]:
    por_mes, por_categoria, por_territorio, maiores, reconciliacao = resultados
    _exigir(len(reconciliacao) == 1, "a reconciliação deveria ter uma linha")
    linhas, total = reconciliacao[0]
    _exigir(linhas == LINHAS_ESPERADAS, f"reconciliação com {linhas} linhas")
    _exigir(total == TOTAL_ESPERADO, f"reconciliação com total {total}")
    for nome, consulta in (
        ("mês", por_mes),
        ("categoria", por_categoria),
        ("território", por_territorio),
    ):
        soma = sum((linha[-1] for linha in consulta), Decimal(0))
        _exigir(soma == total, f"a soma por {nome} deu {soma}, e não {total}")
    _exigir(len(maiores) == 10, f"a consulta das maiores receitas trouxe {len(maiores)} linhas")
    return linhas, total


def rodar(pasta_sql: Path = PASTA_SQL, gold_local: Path = GOLD_LOCAL) -> tuple[int, Decimal]:
    # O aviso do Command do external schema é esperado: _analisar recusa todos os outros.
    logging.getLogger("sqlglot").setLevel(logging.ERROR)

    carga = dividir_comandos((pasta_sql / "carga.sql").read_text(encoding="utf-8"), "carga.sql")
    consultas = dividir_comandos(
        (pasta_sql / "consultas.sql").read_text(encoding="utf-8"), "consultas.sql"
    )
    tabelas = validar_carga(carga)
    validar_consultas(consultas, tabelas)
    print(f"SQLGLOT_OK comandos={len(carga) + len(consultas)} dialeto=redshift")

    conexao = duckdb.connect(
        ":memory:",
        config={"autoinstall_known_extensions": False, "autoload_known_extensions": False},
    )
    try:
        caminho = gold_local.as_posix().replace("'", "''")
        conexao.execute(f"attach '{caminho}' as gold_local (read_only)")
        validar_colunas_na_gold(conexao, tabelas)
        criar_demo(conexao, tabelas)
        resultados = [conexao.execute(consulta).fetchall() for consulta in consultas]
    finally:
        conexao.close()
    return conferir_totais(resultados)


def main() -> int:
    try:
        linhas, total = rodar()
    except ContratoQuebrado as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1
    print(f"linhas={linhas} total_brl={total}")
    print("REDSHIFT_LOCAL_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
