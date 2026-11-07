"""Roda scripts/rodar-demo-redshift.sh em bash com um aws falso. Nada aqui chega à AWS.

A guarda, o bash e o lançamento vêm de test_verificar_remocao. O aws falso guarda o estado dos
comandos, aplica --query com o jmespath a uma resposta no formato da Data API, formata a saída como
o modo text da CLI, com uma última página vazia, e termina as linhas em CRLF.
"""

import json
import re
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from test_verificar_remocao import GUARDA, IDENTIDADE, Ambiente

RAIZ = Path(__file__).parent.parent
SCRIPT = RAIZ / "scripts" / "rodar-demo-redshift.sh"
CARGA = RAIZ / "scripts" / "redshift" / "carga.sql"
CONSULTAS = RAIZ / "scripts" / "redshift" / "consultas.sql"

ARN_SEGREDO = "arn:aws:secretsmanager:us-east-1:123456789012:secret:redshift!corp-datalake-abc123"
WORKGROUP = "corp-datalake"
LIMITE_PADRAO = "600"
DESLIGAR = "terraform apply -var redshift_enabled=false"

COMANDOS_DA_API = {"execute-statement", "describe-statement", "get-statement-result"}

AWS_FALSO = rf'''
import json
import os
import sys
import time

sys.path.insert(0, os.environ["AWS_FALSO_SITE"])
import jmespath

argv = sys.argv[1:]
if argv == ["__identidade__"]:
    print("{IDENTIDADE}")
    raise SystemExit(0)

with open(os.environ["AWS_FALSO_REGISTRO"], "a", encoding="utf-8") as registro:
    registro.write(json.dumps(argv) + "\n")

with open(os.environ["AWS_FALSO_CENARIO"], encoding="utf-8") as arquivo:
    cenario = json.load(arquivo)
caminho_estado = os.environ["AWS_FALSO_CENARIO"] + ".estado"
estado = []
if os.path.exists(caminho_estado):
    with open(caminho_estado, encoding="utf-8") as arquivo:
        estado = json.load(arquivo)


def opcao(nome):
    return argv[argv.index(nome) + 1] if nome in argv else None


def falhar(codigo, mensagem):
    print(mensagem, file=sys.stderr)
    raise SystemExit(codigo)


def comando():
    posicao = int(opcao("--id").removeprefix("id-"))
    return estado[posicao]


def status_e_erro(item):
    for regra in cenario["estados"]:
        if regra["contem"] in item["sql"]:
            sequencia = regra["sequencia"]
            return sequencia[min(item["consultas"], len(sequencia) - 1)], regra.get("erro")
    return "FINISHED", None


if argv[0] != "redshift-data":
    falhar(252, f"aws falso: serviço inesperado: {{argv[0]}}")
sub = argv[1]
falha = cenario["falhas"].get(sub)
if falha:
    falhar(falha["codigo"], falha["mensagem"])

paginas = None
if sub == "execute-statement":
    estado.append({{"sql": opcao("--sql"), "consultas": 0}})
    paginas = [{{"Id": f"id-{{len(estado) - 1}}", "Database": opcao("--database")}}]
elif sub == "describe-statement":
    item = comando()
    status, erro = status_e_erro(item)
    item["consultas"] += 1
    for regra in cenario["estados"]:
        if regra["contem"] in item["sql"]:
            time.sleep(regra.get("atraso", 0))
            break
    paginas = [{{"Status": status, **({{"Error": erro}} if erro else {{}})}}]
elif sub == "get-statement-result":
    item = comando()
    if status_e_erro(item)[0] != "FINISHED" or not item["sql"].lstrip().startswith("select"):
        falhar(254, "An error occurred (ResourceNotFoundException): sem resultado")
    for regra in cenario["resultados"]:
        if regra["contem"] in item["sql"]:
            paginas = [{{"Records": regra["registros"]}}, {{}}]
            break
    else:
        falhar(252, "aws falso: consulta sem resultado no cenário: " + item["sql"])
else:
    falhar(252, f"aws falso: chamada desconhecida: {{sub}}")

with open(caminho_estado, "w", encoding="utf-8") as arquivo:
    json.dump(estado, arquivo)


def como_texto(valor):
    if valor is None:
        return "None"
    if isinstance(valor, list):
        if valor and all(isinstance(item, list) for item in valor):
            return "\r\n".join(como_texto(item) for item in valor)
        return "\t".join(str(item) for item in valor)
    return str(valor)


consulta = opcao("--query")
saida = "".join(como_texto(jmespath.search(consulta, p)) + "\r\n" for p in paginas)
sys.stdout.buffer.write(saida.encode("utf-8"))
'''


def _texto(valor: str) -> dict[str, str]:
    return {"stringValue": valor}


def _reconciliacao(linhas: int, total: str | None) -> list[list[dict[str, Any]]]:
    soma = _texto(total) if total is not None else {"isNull": True}
    return [[{"longValue": linhas}, soma]]


def _resultados(
    demo: list[list[dict[str, Any]]] | None = None,
    externo: list[list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    """Na ordem de busca: o aws falso usa a primeira regra cujo texto está no SQL."""
    return [
        {
            "contem": "from gold_externo.fct_vendas",
            "registros": _reconciliacao(121317, "588918697.22") if externo is None else externo,
        },
        {
            "contem": "count(*)",
            "registros": _reconciliacao(121317, "588918697.22") if demo is None else demo,
        },
        {
            "contem": "group by d.ano_mes",
            "registros": [[_texto("2011-05"), _texto("1000.50")]],
        },
        {
            "contem": "group by p.categoria",
            "registros": [[_texto("Bikes"), _texto("1000.50")]],
        },
        {
            "contem": "group by t.territorio",
            "registros": [[_texto("Southwest"), _texto("1000.50")], [{"isNull": True}, _texto("2")]],
        },
        {
            "contem": "group by p.product_id",
            "registros": [[{"longValue": 782}, _texto("Mountain-200 Black, 38"), _texto("1000.50")]],
        },
    ]


class AmbienteDemo(Ambiente):
    def definir(
        self,
        resultados: list[dict[str, Any]] | None = None,
        estados: list[dict[str, Any]] | None = None,
        falhas: dict[str, Any] | None = None,
    ) -> None:
        conteudo = {
            "resultados": _resultados() if resultados is None else resultados,
            "estados": estados or [],
            "falhas": falhas or {},
        }
        self.cenario.write_text(json.dumps(conteudo), encoding="utf-8")

    def demo(self, **variaveis: str):
        ambiente = {
            "REDSHIFT_WORKGROUP": WORKGROUP,
            "REDSHIFT_SECRET_ARN": ARN_SEGREDO,
            "REDSHIFT_INTERVALO_SEGUNDOS": "0",
            **variaveis,
        }
        ambiente = {nome: valor for nome, valor in ambiente.items() if valor is not None}
        feito = self.rodar(SCRIPT, **ambiente)
        assert feito.returncode != GUARDA, feito.stderr
        return feito

    def sqls(self) -> list[str]:
        return [
            chamada[chamada.index("--sql") + 1]
            for chamada in self.chamadas()
            if chamada[1] == "execute-statement"
        ]


@pytest.fixture
def aws() -> Iterator[AmbienteDemo]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
        raiz = Path(pasta)
        binario = raiz / "bin"
        binario.mkdir()
        (raiz / "aws_falso.py").write_text(AWS_FALSO, encoding="utf-8", newline="\n")
        lancador = binario / "aws"
        lancador.write_text(
            "#!/usr/bin/env bash\n"
            f'exec "{Path(sys.executable).as_posix()}" -I -S -X utf8 '
            f'"{(raiz / "aws_falso.py").as_posix()}" "$@"\n',
            encoding="utf-8",
            newline="\n",
        )
        lancador.chmod(0o755)
        ambiente = AmbienteDemo(raiz, raiz / "chamadas.jsonl", raiz / "cenario.json")
        ambiente.definir()
        yield ambiente


def _comandos_do_arquivo(caminho: Path) -> list[str]:
    linhas = caminho.read_text(encoding="utf-8").splitlines()
    corpo = "\n".join(linha for linha in linhas if not linha.lstrip().startswith("--"))
    return [parte.strip() for parte in corpo.split(";") if parte.strip()]


def _esperados() -> list[str]:
    return _comandos_do_arquivo(CARGA) + _comandos_do_arquivo(CONSULTAS)


# Barreira


def test_guarda_barra_um_aws_que_nao_e_o_falso(aws):
    (aws.pasta / "bin" / "aws").unlink()
    marca = aws.pasta / "rodou"
    sonda = aws.pasta / "sonda.sh"
    sonda.write_text(f'echo sim > "{marca.as_posix()}"\n', encoding="utf-8", newline="\n")

    feito = aws.rodar(sonda)

    assert feito.returncode == GUARDA, feito.stderr
    assert not marca.exists()


# Variáveis


@pytest.mark.parametrize(
    "variaveis",
    [
        pytest.param({"REDSHIFT_WORKGROUP": None, "REDSHIFT_SECRET_ARN": None}, id="nenhuma"),
        pytest.param({"REDSHIFT_WORKGROUP": None}, id="sem-workgroup"),
        pytest.param({"REDSHIFT_SECRET_ARN": None}, id="sem-arn"),
        pytest.param({"REDSHIFT_WORKGROUP": ""}, id="workgroup-vazio"),
        pytest.param({"REDSHIFT_WORKGROUP": '"corp-datalake"'}, id="workgroup-com-aspas"),
        pytest.param({"REDSHIFT_WORKGROUP": "null"}, id="workgroup-null"),
        pytest.param({"REDSHIFT_SECRET_ARN": "null"}, id="arn-null"),
    ],
)
def test_variaveis_ausentes_dao_dois_sem_chamadas_e_dizem_como_obter(aws, variaveis):
    feito = aws.demo(**variaveis)

    assert feito.returncode == 2, feito.stdout + feito.stderr
    assert aws.chamadas() == []
    assert "terraform -chdir=infra/terraform output -raw redshift_workgroup" in feito.stderr
    assert "terraform -chdir=infra/terraform output -raw redshift_admin_secret_arn" in feito.stderr
    assert "REDSHIFT_DEMO_OK" not in feito.stdout


@pytest.mark.parametrize("nome", ["REDSHIFT_LIMITE_SEGUNDOS", "REDSHIFT_INTERVALO_SEGUNDOS"])
def test_limite_invalido_da_dois_sem_chamadas(aws, nome):
    feito = aws.demo(**{nome: "dez"})

    assert feito.returncode == 2
    assert aws.chamadas() == []


# Sucesso


def test_sucesso_imprime_ok_e_o_comando_para_desligar(aws):
    feito = aws.demo()

    assert feito.returncode == 0, feito.stdout + feito.stderr
    assert "REDSHIFT_DEMO_OK" in feito.stdout.splitlines()
    ultima = feito.stdout.strip().splitlines()[-1]
    assert ultima.endswith(DESLIGAR)
    assert "infra/terraform" in ultima


def test_executa_um_comando_por_vez_na_ordem_dos_arquivos(aws):
    aws.demo()

    externo = "select count(*) as linhas, sum(line_total_brl) as receita_brl from gold_externo.fct_vendas"
    assert aws.sqls() == [*_esperados(), externo]
    # Cada envio só vem depois de o anterior terminar.
    subcomandos = [chamada[1] for chamada in aws.chamadas()]
    for posicao, sub in enumerate(subcomandos):
        if sub == "execute-statement" and posicao:
            assert subcomandos[posicao - 1] != "execute-statement"
    assert subcomandos.count("execute-statement") == subcomandos.count("describe-statement")
    # Só as consultas têm resultado: os 5 de consultas.sql e a reconciliação contra a gold externa.
    assert subcomandos.count("get-statement-result") == 6


def test_todas_as_chamadas_sao_da_data_api_e_nenhuma_le_o_segredo(aws):
    feito = aws.demo()

    assert feito.returncode == 0, feito.stderr
    chamadas = aws.chamadas()
    assert chamadas
    for chamada in chamadas:
        assert chamada[0] == "redshift-data", chamada
        assert chamada[1] in COMANDOS_DA_API, chamada
        assert chamada[chamada.index("--region") + 1] == "us-east-1", chamada
        assert "--no-cli-pager" in chamada, chamada
        assert chamada[chamada.index("--cli-connect-timeout") + 1] == "10", chamada
        assert chamada[chamada.index("--cli-read-timeout") + 1] == "30", chamada
        assert chamada[chamada.index("--output") + 1] == "text", chamada
    for chamada in chamadas:
        if chamada[1] == "execute-statement":
            assert chamada[chamada.index("--secret-arn") + 1] == ARN_SEGREDO
            assert chamada[chamada.index("--workgroup-name") + 1] == WORKGROUP
            assert chamada[chamada.index("--database") + 1] == "demo"
        else:
            assert "--secret-arn" not in chamada
    # O ARN nem aparece na saída, e o script não tem como pedir o valor.
    assert ARN_SEGREDO not in feito.stdout + feito.stderr
    assert "get-secret-value" not in SCRIPT.read_text(encoding="utf-8")


def test_sql_enviado_nao_tem_comentario_nem_ponto_e_virgula(aws):
    aws.demo()

    for sql in aws.sqls():
        assert ";" not in sql
        assert "--" not in sql


def test_imprime_os_resultados_das_consultas_sem_o_none_das_paginas_vazias(aws):
    feito = aws.demo()

    saida = feito.stdout
    assert "\r" not in saida
    assert "2011-05\t1000.50" in saida
    assert "Bikes\t1000.50" in saida
    assert "Southwest\t1000.50" in saida
    assert "NULL\t2" in saida
    assert "782\tMountain-200 Black, 38\t1000.50" in saida
    assert "121317\t588918697.22" in saida
    assert "None" not in saida
    assert "Receita em BRL por território" in saida
    assert "As 10 maiores receitas por produto" in saida


def test_espera_passar_pelos_estados_intermediarios(aws):
    aws.definir(
        estados=[
            {
                "contem": "create table demo.fct_vendas",
                "sequencia": ["SUBMITTED", "PICKED", "STARTED", "FINISHED"],
            }
        ]
    )

    feito = aws.demo()

    assert feito.returncode == 0, feito.stderr
    assert "REDSHIFT_DEMO_OK" in feito.stdout
    assert [c[1] for c in aws.chamadas()].count("describe-statement") == len(aws.sqls()) + 3


# Falhas


@pytest.mark.parametrize("estado", ["FAILED", "ABORTED"])
@pytest.mark.parametrize(
    ("contem", "citado"),
    [
        pytest.param(
            "create table demo.fct_vendas", "carga.sql, comando 4: create table demo.fct_vendas", id="carga"
        ),
        pytest.param(
            "group by t.territorio", "consultas.sql, comando 3: Receita em BRL por território", id="consulta"
        ),
    ],
)
def test_falha_para_no_comando_certo(aws, estado, contem, citado):
    aws.definir(estados=[{"contem": contem, "sequencia": [estado], "erro": "permission denied"}])

    feito = aws.demo()

    assert feito.returncode == 1, feito.stdout + feito.stderr
    assert citado in feito.stderr
    assert estado in feito.stderr
    assert "permission denied" in feito.stderr
    assert "REDSHIFT_DEMO_OK" not in feito.stdout
    assert contem in aws.sqls()[-1], "seguiu para o próximo comando"
    assert DESLIGAR in feito.stdout


def test_tempo_excedido_para_no_comando_e_diz_como_cancelar(aws):
    aws.definir(estados=[{"contem": "drop table if exists demo.dim_produto", "sequencia": ["STARTED"]}])

    # O limite vale por comando, e SECONDS tem resolução de 1 s: 1 pararia um comando rápido.
    feito = aws.demo(REDSHIFT_LIMITE_SEGUNDOS="3")

    assert feito.returncode == 1, feito.stdout + feito.stderr
    assert "tempo excedido" in feito.stderr
    assert "drop table if exists demo.dim_produto" in feito.stderr
    assert "cancel-statement" in feito.stderr
    assert aws.sqls()[-1] == "drop table if exists demo.dim_produto"
    assert "REDSHIFT_DEMO_OK" not in feito.stdout
    assert DESLIGAR in feito.stdout


@pytest.mark.parametrize(
    "estado",
    ["FINISHED", "FAILED"],
)
def test_resposta_depois_do_prazo_para_antes_do_comando_seguinte(aws, estado):
    sql = "create schema if not exists demo"
    aws.definir(estados=[{"contem": sql, "sequencia": [estado], "atraso": 4}])

    feito = aws.demo(REDSHIFT_LIMITE_SEGUNDOS="3")

    assert feito.returncode == 1, feito.stdout + feito.stderr
    assert "tempo excedido" in feito.stderr
    assert f"Último estado: {estado}" in feito.stderr
    assert sql in feito.stderr
    assert "REDSHIFT_DEMO_OK" not in feito.stdout
    # O registro de chamadas termina no describe atrasado: nada foi enviado depois dele.
    assert aws.sqls()[-1] == sql
    assert aws.chamadas()[-1][1] == "describe-statement"
    assert DESLIGAR in feito.stdout


def test_espera_nunca_passa_do_tempo_restante(aws):
    sql = "create schema if not exists demo"
    aws.definir(estados=[{"contem": sql, "sequencia": ["STARTED"]}])

    inicio = time.monotonic()
    feito = aws.demo(REDSHIFT_LIMITE_SEGUNDOS="3", REDSHIFT_INTERVALO_SEGUNDOS="60")
    duracao = time.monotonic() - inicio

    assert feito.returncode == 1, feito.stdout + feito.stderr
    assert "tempo excedido" in feito.stderr
    assert duracao < 30, "dormiu o intervalo inteiro em vez do tempo restante"
    assert aws.sqls()[-1] == sql
    # Uma consulta no início e outra ao fim da espera encurtada.
    assert [c[1] for c in aws.chamadas()].count("describe-statement") == 3


def test_o_limite_padrao_e_de_dez_minutos():
    assert f"REDSHIFT_LIMITE_SEGUNDOS:-{LIMITE_PADRAO}" in SCRIPT.read_text(encoding="utf-8")


def test_estado_desconhecido_para(aws):
    aws.definir(estados=[{"contem": "create schema", "sequencia": ["ESTADO_NOVO"]}])

    feito = aws.demo()

    assert feito.returncode == 1
    assert "ESTADO_NOVO" in feito.stderr
    assert "create schema" in aws.sqls()[-1]


@pytest.mark.parametrize("sub", sorted(COMANDOS_DA_API))
def test_falha_da_cli_termina_com_um_e_a_mensagem_dela(aws, sub):
    mensagem = "An error occurred (AccessDeniedException): sem permissão"
    aws.definir(falhas={sub: {"codigo": 254, "mensagem": mensagem}})

    feito = aws.demo()

    assert feito.returncode == 1, feito.stdout + feito.stderr
    assert mensagem in feito.stderr
    assert "NÃO terminou" in feito.stderr
    assert "REDSHIFT_DEMO_OK" not in feito.stdout
    assert aws.chamadas()[-1][1] == sub


# Reconciliação


@pytest.mark.parametrize(
    ("demo", "externo"),
    [
        pytest.param(_reconciliacao(121316, "588918697.22"), None, id="contagem"),
        pytest.param(_reconciliacao(121317, "588918697.21"), None, id="soma"),
        pytest.param(None, _reconciliacao(121318, "588918697.22"), id="externo"),
    ],
)
def test_divergencia_na_reconciliacao_da_um(aws, demo, externo):
    aws.definir(resultados=_resultados(demo, externo))

    feito = aws.demo()

    assert feito.returncode == 1, feito.stdout + feito.stderr
    assert "divergência" in feito.stderr
    assert "REDSHIFT_DEMO_OK" not in feito.stdout
    assert DESLIGAR in feito.stdout


@pytest.mark.parametrize(
    "vazio",
    [
        pytest.param(_reconciliacao(0, None), id="gold-vazia"),
        pytest.param([], id="sem-registros"),
    ],
)
def test_reconciliacao_sem_valores_nao_e_igualdade(aws, vazio):
    aws.definir(resultados=_resultados(vazio, vazio))

    feito = aws.demo()

    assert feito.returncode == 1, feito.stdout + feito.stderr
    assert "inválido" in feito.stderr
    assert "REDSHIFT_DEMO_OK" not in feito.stdout


# Os arquivos


@pytest.mark.parametrize("caminho", [CARGA, CONSULTAS], ids=lambda c: c.name)
def test_ponto_e_virgula_so_termina_comando(caminho):
    """O executor divide por `;`: isso só é seguro sem `;` em texto ou comentário."""
    linhas = caminho.read_text(encoding="utf-8").splitlines()
    for numero, linha in enumerate(linhas, start=1):
        onde = f"{caminho.name}:{numero}"
        limpa = linha.strip()
        if limpa.startswith("--"):
            assert ";" not in limpa, f"{onde}: `;` em comentário"
            continue
        assert "--" not in limpa and "/*" not in limpa, f"{onde}: comentário depois de código"
        assert limpa.count("'") % 2 == 0, f"{onde}: texto em mais de uma linha"
        assert ";" not in limpa[:-1], f"{onde}: `;` no meio da linha"
    assert linhas[-1].endswith(";"), f"{caminho.name}: o último comando precisa terminar com `;`"


def test_carga_segue_o_contrato():
    comandos = [re.sub(r"\s+", " ", c) for c in _comandos_do_arquivo(CARGA)]

    assert comandos[0] == (
        "create external schema if not exists gold_externo from data catalog "
        "database 'corp_datalake_gold' iam_role default"
    )
    assert comandos[1] == "create schema if not exists demo"
    pares = comandos[2:]
    assert len(pares) == 8
    for indice, tabela in enumerate(["fct_vendas", "dim_produto", "dim_territorio", "dim_data"]):
        assert pares[2 * indice] == f"drop table if exists demo.{tabela}"
        criacao = pares[2 * indice + 1]
        assert criacao.startswith(f"create table demo.{tabela} ")
        assert criacao.endswith(f"from gold_externo.{tabela}")
        assert "*" not in criacao
        if tabela == "fct_vendas":
            assert " distkey(product_id) sortkey(data_pedido) as select " in criacao
        else:
            assert " diststyle all as select " in criacao


def test_consultas_so_leem_demo_e_a_ultima_e_a_reconciliacao():
    comandos = _comandos_do_arquivo(CONSULTAS)

    assert len(comandos) == 5
    for comando in comandos:
        assert comando.startswith("select")
        assert set(re.findall(r"\b(?:from|join)\s+(\w+)\.", comando)) == {"demo"}
    assert re.sub(r"\s+", " ", comandos[-1]) == (
        "select count(*) as linhas, sum(line_total_brl) as receita_brl from demo.fct_vendas"
    )


@pytest.mark.parametrize(
    "caminho",
    [SCRIPT, RAIZ / "scripts" / "testar-redshift-local.sh"],
    ids=lambda c: c.name,
)
def test_scripts_usam_lf_e_as_opcoes_do_contrato(caminho):
    corpo = caminho.read_bytes()

    assert b"\r" not in corpo
    assert corpo.startswith(b"#!/usr/bin/env bash\n")
    assert b"set -euo pipefail\n" in corpo
