"""Gera em data/silver/ a mesma silver do pipeline, com as regras reais e sem chamar a AWS.

Baixa o que falta em data/raw/ e reaproveita o resto. A janela do PTAX e o load_date são fixos,
para a execução local ser repetível. Rode com o Python do .venv, de qualquer diretório.
"""

import sys
import time
from collections.abc import Callable, Iterable
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

# As importações dependem do caminho acima.
from datalake.contratos import COLUNAS_PTAX, CONTRATOS, Coluna, Tabela  # noqa: E402
from datalake.fontes import MOEDAS, chave_ptax, url_ptax, url_tabela  # noqa: E402
from datalake.ingestao import (  # noqa: E402
    ErroPermanente,
    ErroTransitorio,
    _baixar,
    _validar_ptax,
)
from datalake.transformacao import (  # noqa: E402
    DESTINO_PTAX,
    Resultado,
    destino_tabela,
    parquet_em_bytes,
    transformar_ptax,
    transformar_tabela,
)

INICIO_PTAX = date(2022, 1, 1)
FIM_PTAX = date(2026, 10, 31)
LOAD_DATE = FIM_PTAX
TENTATIVAS = 3
ESPERA_SEGUNDOS = 5

Baixador = Callable[[str], bytes]


def baixar_com_tentativas(url: str) -> bytes:
    for tentativa in range(1, TENTATIVAS + 1):
        try:
            return _baixar(url)
        except ErroTransitorio:
            if tentativa == TENTATIVAS:
                raise
            time.sleep(ESPERA_SEGUNDOS)
    raise AssertionError("inalcançável")


class Origem:
    """Entrega os bytes da raw local e baixa só o que ainda não está lá."""

    def __init__(self, pasta: Path, baixar: Baixador) -> None:
        self.pasta = pasta
        self.baixar = baixar
        self.baixados = 0

    def obter(self, nome: str, url: str, validar: Callable[[bytes], None] | None = None) -> bytes:
        caminho = self.pasta / nome
        if caminho.exists():
            return caminho.read_bytes()
        corpo = self.baixar(url)
        if not corpo.strip():
            raise ErroPermanente(f"corpo vazio em {url}")
        if validar is not None:
            validar(corpo)
        _gravar(caminho, corpo)
        self.baixados += 1
        return corpo


def _gravar(caminho: Path, corpo: bytes) -> None:
    # O nome final só aparece com o arquivo completo, para uma falha não virar cache.
    caminho.parent.mkdir(parents=True, exist_ok=True)
    parcial = caminho.with_name(f"{caminho.name}.parcial")
    parcial.write_bytes(corpo)
    parcial.replace(caminho)


def _publicar(
    silver: Path, tabela_glue: str, resultado: Resultado, colunas: tuple[Coluna, ...]
) -> int:
    if resultado.rejeicoes:
        primeira = resultado.rejeicoes[0]
        raise ErroPermanente(
            f"{tabela_glue}: {len(resultado.rejeicoes)} rejeitadas em {resultado.lidas} lidas; "
            f"primeira na linha {primeira['linha']}, motivo {primeira['motivo']}"
        )
    _gravar(silver / tabela_glue / "dados.parquet", parquet_em_bytes(resultado.linhas, colunas))
    return len(resultado.linhas)


def gerar(
    raiz: Path = RAIZ,
    baixar: Baixador = baixar_com_tentativas,
    tabelas: Iterable[Tabela] = CONTRATOS.values(),
) -> tuple[dict[str, int], int]:
    """Devolve as linhas gravadas por tabela e quantos arquivos foram baixados."""
    origem = Origem(raiz / "data" / "raw", baixar)
    silver = raiz / "data" / "silver"
    linhas: dict[str, int] = {}

    for tabela in tabelas:
        corpo = origem.obter(f"{tabela.origem}.csv", url_tabela(tabela.origem))
        resultado = transformar_tabela(corpo, tabela, LOAD_DATE)
        tabela_glue = destino_tabela(tabela, LOAD_DATE).tabela_glue
        linhas[tabela_glue] = _publicar(silver, tabela_glue, resultado, tabela.colunas_silver)

    objetos = [
        (
            chave_ptax(moeda, LOAD_DATE, INICIO_PTAX, FIM_PTAX),
            origem.obter(
                f"ptax_{moeda}.json", url_ptax(moeda, INICIO_PTAX, FIM_PTAX), _validar_ptax
            ),
        )
        for moeda in sorted(MOEDAS)
    ]
    tabela_ptax = DESTINO_PTAX.tabela_glue
    linhas[tabela_ptax] = _publicar(silver, tabela_ptax, transformar_ptax(objetos), COLUNAS_PTAX)
    return linhas, origem.baixados


def main() -> None:
    linhas, baixados = gerar()
    print(f"SILVER_LOCAL_OK tabelas={len(linhas)} linhas={sum(linhas.values())} baixados={baixados}")


if __name__ == "__main__":
    main()
