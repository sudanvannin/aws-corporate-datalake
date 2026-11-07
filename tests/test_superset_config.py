"""Confere, sem Docker, os contratos de segurança e de versão do Superset local."""

import re
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[1]
PASTA = RAIZ / "local" / "superset"
DEFINICOES = PASTA / "dashboards"
UUID_LOCAL = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-a000-[0-9a-f]{12}$")
SEGREDOS = ("SUPERSET_SECRET_KEY", "SUPERSET_ADMIN_PASSWORD")
REPASSADAS = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "ATHENA_S3_STAGING_DIR",
    "ATHENA_WORK_GROUP",
)


@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load((PASTA / "docker-compose.yml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def servico(compose):
    return compose["services"]["superset"]


@pytest.fixture(scope="module")
def dockerfile():
    return (PASTA / "Dockerfile").read_text(encoding="utf-8")


def yamls():
    return sorted(DEFINICOES.rglob("*.yaml"))


def carregar(*partes):
    return yaml.safe_load(DEFINICOES.joinpath(*partes).read_text(encoding="utf-8"))


def fontes_de_bind(servico):
    return [v["source"] for v in servico["volumes"] if isinstance(v, dict) and v["type"] == "bind"]


def test_compose_tem_um_unico_servico(compose):
    assert list(compose["services"]) == ["superset"]


def test_compose_expoe_so_a_interface_local(servico):
    assert servico["ports"] == ["127.0.0.1:8088:8088"]


def test_compose_nao_monta_aws_nem_a_raiz(servico):
    assert len(servico["volumes"]) == 3
    for volume in servico["volumes"]:
        assert ".aws" not in str(volume)
    pasta_do_compose = PASTA.resolve()
    origens = {(pasta_do_compose / fonte).resolve() for fonte in fontes_de_bind(servico)}
    assert origens == {RAIZ / "data" / "dbt-local.duckdb", DEFINICOES}
    assert RAIZ not in origens


def test_compose_monta_os_binds_em_somente_leitura_e_sem_criar_origem(servico):
    binds = [v for v in servico["volumes"] if isinstance(v, dict)]
    assert binds
    for bind in binds:
        assert bind["read_only"] is True
        assert bind["bind"]["create_host_path"] is False


def test_compose_guarda_metadados_em_volume_nomeado(compose, servico):
    assert "metadados:/app/superset_home" in servico["volumes"]
    assert "metadados" in compose["volumes"]


@pytest.mark.parametrize("nome", SEGREDOS)
def test_compose_exige_os_segredos_do_ambiente(servico, nome):
    assert servico["environment"][nome] == f"${{{nome}:?}}"


@pytest.mark.parametrize("nome", REPASSADAS)
def test_compose_repassa_sem_valor_padrao(servico, nome):
    assert servico["environment"][nome] is None


def test_compose_nao_tem_valor_literal_no_ambiente(servico):
    assert set(servico["environment"]) == set(SEGREDOS) | set(REPASSADAS)


def test_compose_nao_tem_valor_padrao_de_variavel():
    texto = (PASTA / "docker-compose.yml").read_text(encoding="utf-8")
    assert not re.search(r"\$\{[^}]*:?-", texto)


def test_dockerfile_fixa_a_versao_exata(dockerfile):
    origens = re.findall(r"^FROM (\S+)", dockerfile, flags=re.M)
    assert len(origens) == 1
    assert re.fullmatch(
        r"apache/superset:\d+\.\d+\.\d+(-py\d+)?@sha256:[0-9a-f]{64}", origens[0]
    )
    assert "latest" not in dockerfile


def test_dockerfile_fixa_os_pacotes(dockerfile):
    assert re.search(r"^\s+duckdb==\d+\.\d+\.\d+ ", dockerfile, flags=re.M)
    assert re.search(r"^\s+duckdb-engine==\d+\.\d+\.\d+ ", dockerfile, flags=re.M)
    assert re.search(r'^\s+"PyAthena\[sqlalchemy\]==\d+\.\d+\.\d+" ', dockerfile, flags=re.M)


def test_duckdb_e_o_mesmo_do_dbt(dockerfile):
    requisitos = (RAIZ / "requirements-dbt.txt").read_text(encoding="utf-8")
    versao = re.search(r"^duckdb==(\S+)$", requisitos, flags=re.M).group(1)
    assert f"duckdb=={versao} " in dockerfile


def test_config_le_o_segredo_do_ambiente_e_nao_libera_ctas():
    texto = (PASTA / "superset_config.py").read_text(encoding="utf-8")
    assert 'SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]' in texto
    assert "SQLLAB_CTAS_NO_LIMIT" not in texto


def test_yamls_nao_tem_senha_nem_chave():
    assert yamls()
    proibido = re.compile(r"password|passwd|secret|AKIA|aws_access|token", re.IGNORECASE)
    for caminho in yamls():
        assert not proibido.search(caminho.read_text(encoding="utf-8")), caminho


def test_gold_local_e_somente_leitura_e_sem_dml():
    banco = carregar("databases", "gold_local.yaml")
    assert banco["sqlalchemy_uri"].startswith("duckdb:////data/dbt-local.duckdb?")
    assert "access_mode=READ_ONLY" in banco["sqlalchemy_uri"]
    assert banco["allow_dml"] is False
    assert banco["allow_ctas"] is False
    assert banco["allow_cvas"] is False
    assert banco["allow_file_upload"] is False


def test_uuids_tem_o_bloco_trocado_para_o_athena():
    # provisionar.sh troca -a000- por -b000-: uma UUID fora do padrão sobrescreveria o dashboard local.
    for caminho in yamls():
        definicao = yaml.safe_load(caminho.read_text(encoding="utf-8"))
        if "uuid" in definicao:
            assert UUID_LOCAL.match(definicao["uuid"]), caminho


def test_dashboard_tem_os_quatro_graficos_e_as_referencias_existem():
    graficos = {
        carregar("charts", caminho.name)["uuid"]: carregar("charts", caminho.name)
        for caminho in (DEFINICOES / "charts").glob("*.yaml")
    }
    datasets = {
        yaml.safe_load(caminho.read_text(encoding="utf-8"))["table_name"]: yaml.safe_load(
            caminho.read_text(encoding="utf-8")
        )
        for caminho in (DEFINICOES / "datasets" / "gold_local").glob("*.yaml")
    }
    painel = carregar("dashboards", "vendas.yaml")
    no_painel = {
        item["meta"]["uuid"]
        for item in painel["position"].values()
        if isinstance(item, dict) and item.get("type") == "CHART"
    }
    assert painel["dashboard_title"] == "Vendas"
    assert len(graficos) == 4
    assert no_painel == set(graficos)
    assert {"fct_vendas", "dim_data", "dim_produto", "dim_territorio"} <= set(datasets)
    uuids_de_dataset = {d["uuid"] for d in datasets.values()}
    assert {g["dataset_uuid"] for g in graficos.values()} <= uuids_de_dataset


def test_teste_local_nunca_define_as_variaveis_do_athena():
    texto = (RAIZ / "scripts" / "testar-superset-local.sh").read_text(encoding="utf-8")
    assert not re.search(r"(^|\s)(export\s+)?ATHENA_(S3_STAGING_DIR|WORK_GROUP)=", texto)
    assert "unset ATHENA_S3_STAGING_DIR ATHENA_WORK_GROUP" in texto


def test_teste_local_nao_le_arquivos_de_ambiente_do_compose():
    texto = (RAIZ / "scripts" / "testar-superset-local.sh").read_text(encoding="utf-8")
    assert re.search(r"^unset COMPOSE_ENV_FILES$", texto, flags=re.M)
    assert re.search(r'^env_vazio="\$\(mktemp [^)]+\)"$', texto, flags=re.M)
    assert re.search(r'^compose=\(docker compose --env-file "\$env_vazio" ', texto, flags=re.M)
    # Todas as chamadas passam pela lista que tem o --env-file.
    assert len(re.findall(r"docker compose", texto)) == 1


def test_teste_local_confere_o_isolamento_antes_de_subir():
    texto = (RAIZ / "scripts" / "testar-superset-local.sh").read_text(encoding="utf-8")
    assert texto.index('"${compose[@]}" config --format json') < texto.index('"${compose[@]}" build')
    assert texto.index('"${compose[@]}" config --format json') < texto.index('"${compose[@]}" up -d')
    for nome in REPASSADAS:
        assert f'"{nome}"' in texto
