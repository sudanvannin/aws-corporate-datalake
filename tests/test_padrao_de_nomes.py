"""ADR 0003: tabela da silver como `<origem>_<tabela>` e nenhum domínio na raw nem na silver."""

import re
from datetime import date
from pathlib import Path

import pytest
import yaml

from datalake.contratos import CONTRATOS
from datalake.fontes import MOEDAS, TABELAS, chave_ptax, chave_tabela
from datalake.transformacao import DESTINO_PTAX, Destino, destino_tabela, tabela_glue
from datalake.vendas_spark import prefixo_temporario

RAIZ = Path(__file__).resolve().parents[1]
DIA = date(2026, 11, 7)
DOMINIOS = frozenset(TABELAS.values())
FORMA = re.compile(r"(?P<origem>adventureworks|bcb)_[a-z][a-z0-9]*(_[a-z0-9]+)*")

todas = pytest.mark.parametrize("nome", sorted(CONTRATOS), ids=sorted(CONTRATOS))


def _sem_dominio(texto: str) -> None:
    pedacos = set(re.split(r"[/_=.]", texto))
    assert not pedacos & DOMINIOS, f"domínio em {texto}"


def _caminhos(destino: Destino) -> list[str]:
    location = tabela_glue(destino, "silver", ())["StorageDescriptor"]["Location"]
    return [destino.tabela_glue, destino.pasta, destino.key, destino.quarentena, location]


def test_o_teste_cobre_as_23_tabelas_e_os_5_dominios():
    assert len(CONTRATOS) == 23
    assert DOMINIOS == {"vendas", "compras", "producao", "rh", "financas"}


@todas
def test_tabela_do_adventureworks_segue_origem_e_tabela(nome):
    tabela = CONTRATOS[nome]
    destino = destino_tabela(tabela, DIA)

    assert FORMA.fullmatch(destino.tabela_glue)
    assert destino.tabela_glue == f"adventureworks_{tabela.nome}"
    assert destino.pasta == f"adventureworks/{tabela.nome}/"
    assert destino.key == f"adventureworks/{tabela.nome}/dados.parquet"
    assert chave_tabela(nome, DIA) == (
        f"adventureworks/{tabela.nome}/load_date=2026-11-07/{nome}.csv"
    )


@todas
def test_raw_e_silver_do_adventureworks_nao_tem_dominio(nome):
    tabela = CONTRATOS[nome]
    for texto in [
        *_caminhos(destino_tabela(tabela, DIA)),
        chave_tabela(nome, DIA),
        prefixo_temporario(tabela, DIA),
    ]:
        _sem_dominio(texto)


def test_ptax_segue_origem_e_tabela_sem_dominio():
    assert FORMA.fullmatch(DESTINO_PTAX.tabela_glue)
    assert DESTINO_PTAX.tabela_glue == "bcb_ptax_cotacao"
    assert DESTINO_PTAX.key == "bcb/ptax_cotacao/dados.parquet"
    for texto in [*_caminhos(DESTINO_PTAX), *(chave_ptax(m, DIA, DIA, DIA) for m in MOEDAS)]:
        _sem_dominio(texto)


def test_fontes_do_dbt_sao_as_tabelas_registradas_no_glue():
    fontes = yaml.safe_load((RAIZ / "dbt" / "models" / "fontes.yml").read_text(encoding="utf-8"))
    (silver,) = fontes["sources"]
    nomes = {tabela["name"] for tabela in silver["tables"]}

    esperado = {destino_tabela(t, DIA).tabela_glue for t in CONTRATOS.values()}
    assert nomes == esperado | {DESTINO_PTAX.tabela_glue}
