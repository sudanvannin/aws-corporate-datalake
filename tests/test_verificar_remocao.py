"""Roda scripts/verificar-remocao.sh em bash com um aws falso. Nada aqui chega à AWS.

O aws falso aplica --query com o jmespath, como a CLI, a uma resposta no formato da API. É um
Python nativo, como o aws.exe, e termina as linhas em CRLF. Assim, os testes pegam consulta com
campo errado, argumento alterado pelo Git Bash e o None das páginas vazias.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jmespath
import pytest

RAIZ = Path(__file__).parent.parent
SCRIPT = RAIZ / "scripts" / "verificar-remocao.sh"
PROJETO = "corp-datalake"
GUARDA = 99
IDENTIDADE = "aws-falso-deste-teste"

VAZIAS: dict[str, dict[str, list[Any]]] = {
    "secretsmanager list-secrets": {"SecretList": []},
    "resourcegroupstaggingapi get-resources": {"ResourceTagMappingList": []},
    "s3api list-buckets": {"Buckets": []},
    "redshift-serverless list-workgroups": {"workgroups": []},
    "redshift-serverless list-namespaces": {"namespaces": []},
    "logs describe-log-groups": {"logGroups": []},
    "iam list-roles": {"Roles": []},
    "stepfunctions list-state-machines": {"stateMachines": []},
    "glue get-databases": {"DatabaseList": []},
    "athena list-work-groups": {"WorkGroups": []},
}

# Sem isto, o aws falso não seria o primeiro do PATH. Corre dentro do bash porque o wrapper do Git
# Bash põe os próprios diretórios antes do PATH recebido, e o script só roda se tudo se confirmar.
PREPARO = rf"""
falso="$(cd "$AWS_FALSO_DIR" && pwd)"
export PATH="$falso:/usr/bin:/bin"
hash -r
if [ "$(type -P aws)" != "$falso/aws" ]; then
  echo "GUARDA: o aws encontrado não é o falso: $(type -P aws)" >&2
  exit {GUARDA}
fi
identidade="$(aws __identidade__ | tr -d '\r')"
if [ "$identidade" != "{IDENTIDADE}" ]; then
  echo "GUARDA: o aws não se identificou como falso" >&2
  exit {GUARDA}
fi
exec "$BASH" "$@"
"""

AWS_FALSO = rf'''
import json
import os
import sys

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

chave = " ".join(argv[:2])
falha = cenario["falhas"].get(chave) or cenario["falhas"].get("*")
if falha:
    print(falha["mensagem"], file=sys.stderr)
    raise SystemExit(falha["codigo"])
if chave not in cenario["respostas"]:
    print(f"aws falso: chamada desconhecida: {{chave}}", file=sys.stderr)
    raise SystemExit(252)


def opcao(nome):
    return argv[argv.index(nome) + 1] if nome in argv else None


resposta = cenario["respostas"][chave]
# O que a própria API filtra antes de o --query entrar.
if chave == "logs describe-log-groups":
    prefixo = opcao("--log-group-name-prefix")
    resposta = {{"logGroups": [
        g for g in resposta["logGroups"] if g["logGroupName"].startswith(prefixo)
    ]}}
elif chave == "secretsmanager list-secrets" and "--include-planned-deletion" not in argv:
    resposta = {{"SecretList": [s for s in resposta["SecretList"] if "DeletedDate" not in s]}}
elif chave == "resourcegroupstaggingapi get-resources":
    filtro = opcao("--tag-filters")
    tag_chave, tag_valor = filtro.removeprefix("Key=").split(",Values=")
    resposta = {{"ResourceTagMappingList": [
        r for r in resposta["ResourceTagMappingList"]
        if {{"Key": tag_chave, "Value": tag_valor}} in r["Tags"]
    ]}}


def como_texto(valor):
    if valor is None:
        return "None"
    if isinstance(valor, list):
        return "\t".join(str(item) for item in valor)
    return str(valor)


# Como a CLI no modo text: --query vale por página, e a última página aqui vem vazia.
consulta = opcao("--query")
paginas = [resposta, {{}}]
saida = "".join(como_texto(jmespath.search(consulta, p)) + "\r\n" for p in paginas)
sys.stdout.buffer.write(saida.encode("utf-8"))
'''


def _bash() -> str:
    """No Windows, o bash do PATH do Python costuma ser o do WSL, em system32: fica de fora."""
    if os.name != "nt":
        caminho = shutil.which("bash")
        assert caminho, "bash não encontrado"
        return caminho
    git = shutil.which("git")
    assert git, "git não encontrado: é por ele que se acha o Git Bash"
    for pasta in Path(git).resolve().parents:
        candidato = pasta / "usr" / "bin" / "bash.exe"
        if candidato.is_file():
            return str(candidato)
    pytest.fail(f"Git Bash não encontrado a partir de {git}")


@dataclass
class Ambiente:
    pasta: Path
    registro: Path
    cenario: Path

    def rodar(self, script: Path, *argumentos: str, **variaveis: str):
        ambiente = {
            nome: os.environ[nome]
            for nome in ("SYSTEMROOT", "TEMP", "TMP")
            if nome in os.environ
        }
        ambiente |= {
            # Segunda barreira: se o guarda falhasse, um aws real não chegaria à AWS.
            "AWS_ACCESS_KEY_ID": "testing",
            "AWS_SECRET_ACCESS_KEY": "testing",
            "AWS_SESSION_TOKEN": "testing",
            "AWS_ENDPOINT_URL": "http://127.0.0.1:9",
            "AWS_EC2_METADATA_DISABLED": "true",
            "AWS_CONFIG_FILE": os.devnull,
            "AWS_SHARED_CREDENTIALS_FILE": os.devnull,
            "AWS_FALSO_DIR": str(self.pasta / "bin"),
            "AWS_FALSO_SITE": str(Path(jmespath.__file__).parent.parent),
            "AWS_FALSO_REGISTRO": str(self.registro),
            "AWS_FALSO_CENARIO": str(self.cenario),
            **variaveis,
        }
        return subprocess.run(
            [_bash(), "-c", PREPARO, "preparo", script.as_posix(), *argumentos],
            # Outro diretório: o script precisa funcionar de qualquer um.
            cwd=self.pasta,
            env=ambiente,
            capture_output=True,
            encoding="utf-8",
            timeout=120,
            check=False,
        )

    def verificar(self, *argumentos: str, **variaveis: str):
        feito = self.rodar(SCRIPT, *argumentos, **variaveis)
        assert feito.returncode != GUARDA, feito.stderr
        return feito

    def definir(self, respostas: dict[str, Any] | None = None, falhas: dict[str, Any] | None = None):
        conteudo = {"respostas": {**VAZIAS, **(respostas or {})}, "falhas": falhas or {}}
        self.cenario.write_text(json.dumps(conteudo), encoding="utf-8")

    def chamadas(self) -> list[list[str]]:
        if not self.registro.exists():
            return []
        linhas = self.registro.read_text(encoding="utf-8").splitlines()
        return [json.loads(linha) for linha in linhas]


@pytest.fixture
def aws() -> Iterator[Ambiente]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
        raiz = Path(pasta)
        binario = raiz / "bin"
        binario.mkdir()
        (raiz / "aws_falso.py").write_text(AWS_FALSO, encoding="utf-8", newline="\n")
        # -S evita carregar o site a cada chamada, e o jmespath vem de AWS_FALSO_SITE.
        lancador = binario / "aws"
        lancador.write_text(
            "#!/usr/bin/env bash\n"
            f'exec "{Path(sys.executable).as_posix()}" -I -S -X utf8 '
            f'"{(raiz / "aws_falso.py").as_posix()}" "$@"\n',
            encoding="utf-8",
            newline="\n",
        )
        lancador.chmod(0o755)
        ambiente = Ambiente(raiz, raiz / "chamadas.jsonl", raiz / "cenario.json")
        ambiente.definir()
        yield ambiente


def _recurso_com_tag(arn: str, projeto: str = PROJETO) -> dict[str, Any]:
    return {"ResourceARN": arn, "Tags": [{"Key": "Project", "Value": projeto}]}


SEGREDO_REDSHIFT = "redshift!corp-datalake-admin_demo-abc123"
ARN_SEGREDO = f"arn:aws:secretsmanager:us-east-1:123456789012:secret:{SEGREDO_REDSHIFT}"
ARN_JOB = "arn:aws:glue:us-east-1:123456789012:job/corp-datalake-vendas-silver"


# Barreira


def _assert_guarda_barra_o_script(aws: Ambiente) -> None:
    marca = aws.pasta / "rodou"
    sonda = aws.pasta / "sonda.sh"
    sonda.write_text(f'echo sim > "{marca.as_posix()}"\n', encoding="utf-8", newline="\n")

    feito = aws.rodar(sonda)

    assert feito.returncode == GUARDA, feito.stderr
    assert not marca.exists()


def test_guarda_recusa_rodar_sem_o_aws_falso_primeiro(aws):
    (aws.pasta / "bin" / "aws").unlink()
    _assert_guarda_barra_o_script(aws)


def test_guarda_recusa_um_aws_que_nao_se_identifica(aws):
    (aws.pasta / "bin" / "aws").write_text(
        "#!/usr/bin/env bash\necho outro\n", encoding="utf-8", newline="\n"
    )
    _assert_guarda_barra_o_script(aws)


def test_guarda_deixa_rodar_com_o_aws_falso_em_primeiro(aws):
    sonda = aws.pasta / "sonda.sh"
    sonda.write_text("type -a -P aws\n", encoding="utf-8", newline="\n")

    feito = aws.rodar(sonda)

    assert feito.returncode == 0, feito.stderr
    primeiro = feito.stdout.split()[0]
    assert primeiro.endswith(f"{aws.pasta.name}/bin/aws")


# Nada sobrou


def test_tudo_vazio_termina_com_zero_e_so_faz_leituras_em_us_east_1(aws):
    feito = aws.verificar()

    assert feito.returncode == 0, feito.stderr
    assert feito.stdout.strip().splitlines() == ["REMOCAO_OK"]
    chamadas = aws.chamadas()
    assert {" ".join(chamada[:2]) for chamada in chamadas} == set(VAZIAS)
    for chamada in chamadas:
        assert chamada[1].split("-")[0] in {"list", "describe", "get"}, chamada
        assert chamada[chamada.index("--region") + 1] == "us-east-1", chamada
    # No Git Bash, um argumento que começa com barra viraria caminho do Windows.
    prefixos = {
        chamada[chamada.index("--log-group-name-prefix") + 1]
        for chamada in chamadas
        if chamada[:2] == ["logs", "describe-log-groups"]
    }
    assert prefixos == {"/aws/lambda/corp-datalake-", "/aws-glue/jobs/"}


def test_recursos_de_outros_projetos_nao_contam(aws):
    aws.definir(
        {
            "resourcegroupstaggingapi get-resources": {
                "ResourceTagMappingList": [_recurso_com_tag("arn:aws:s3:::outro", "outro")]
            },
            "s3api list-buckets": {"Buckets": [{"Name": "corp-datalake2-raw"}, {"Name": "outro"}]},
            "redshift-serverless list-workgroups": {"workgroups": [{"workgroupName": "outro"}]},
            "redshift-serverless list-namespaces": {"namespaces": [{"namespaceName": "outro"}]},
            "secretsmanager list-secrets": {
                "SecretList": [
                    {"Name": "redshift!outro-admin", "ARN": "arn:1"},
                    {"Name": "corp-datalake-sem-relacao", "ARN": "arn:2"},
                    {
                        "Name": "de-outro",
                        "ARN": "arn:3",
                        "Tags": [{"Key": "Project", "Value": "outro"}],
                    },
                ]
            },
            "logs describe-log-groups": {"logGroups": [{"logGroupName": "/aws/lambda/outro-x"}]},
            "iam list-roles": {"Roles": [{"RoleName": "corp-datalake2-x"}, {"RoleName": "outra"}]},
            "stepfunctions list-state-machines": {"stateMachines": [{"name": "outro-pipeline"}]},
            "glue get-databases": {"DatabaseList": [{"Name": "default"}]},
            "athena list-work-groups": {"WorkGroups": [{"Name": "primary"}]},
        }
    )

    feito = aws.verificar()

    assert feito.returncode == 0, feito.stdout
    assert "REMOCAO_OK" in feito.stdout


def test_grupos_de_log_do_glue_sao_so_um_aviso(aws):
    aws.definir(
        {"logs describe-log-groups": {"logGroups": [{"logGroupName": "/aws-glue/jobs/output"}]}}
    )

    feito = aws.verificar()

    assert feito.returncode == 0, feito.stdout
    assert "AVISO" in feito.stdout
    assert "/aws-glue/jobs/output" in feito.stdout
    assert "REMOCAO_OK" in feito.stdout


def test_segredo_ja_marcado_como_apagado_nao_conta_pela_tag(aws):
    aws.definir(
        {
            "secretsmanager list-secrets": {
                "SecretList": [
                    {
                        "Name": SEGREDO_REDSHIFT,
                        "ARN": ARN_SEGREDO,
                        "DeletedDate": "2026-11-07T00:00:00Z",
                        "Tags": [{"Key": "Project", "Value": PROJETO}],
                    }
                ]
            },
            "resourcegroupstaggingapi get-resources": {
                "ResourceTagMappingList": [_recurso_com_tag(ARN_SEGREDO)]
            },
        }
    )

    feito = aws.verificar()

    assert feito.returncode == 0, feito.stdout
    assert "REMOCAO_OK" in feito.stdout


# Sobras


@pytest.mark.parametrize(
    ("chave", "resposta", "esperado"),
    [
        pytest.param(
            "resourcegroupstaggingapi get-resources",
            {"ResourceTagMappingList": [_recurso_com_tag(ARN_JOB)]},
            ARN_JOB,
            id="tag",
        ),
        pytest.param(
            "s3api list-buckets",
            {"Buckets": [{"Name": "corp-datalake-raw-123456789012"}]},
            "corp-datalake-raw-123456789012",
            id="bucket",
        ),
        pytest.param(
            "redshift-serverless list-workgroups",
            {"workgroups": [{"workgroupName": PROJETO}]},
            f"Workgroup do Redshift Serverless: {PROJETO}",
            id="workgroup-redshift",
        ),
        pytest.param(
            "redshift-serverless list-namespaces",
            {"namespaces": [{"namespaceName": PROJETO}]},
            f"Namespace do Redshift Serverless: {PROJETO}",
            id="namespace-redshift",
        ),
        pytest.param(
            "secretsmanager list-secrets",
            {"SecretList": [{"Name": SEGREDO_REDSHIFT, "ARN": ARN_SEGREDO}]},
            SEGREDO_REDSHIFT,
            id="segredo-pelo-nome",
        ),
        pytest.param(
            "secretsmanager list-secrets",
            {
                "SecretList": [
                    {
                        "Name": "senha-qualquer",
                        "ARN": "arn:x",
                        "Tags": [{"Key": "Project", "Value": PROJETO}],
                    }
                ]
            },
            "senha-qualquer",
            id="segredo-pela-tag",
        ),
        pytest.param(
            "logs describe-log-groups",
            {"logGroups": [{"logGroupName": "/aws/lambda/corp-datalake-ingestao"}]},
            "/aws/lambda/corp-datalake-ingestao",
            id="log-lambda",
        ),
        pytest.param(
            "iam list-roles",
            {"Roles": [{"RoleName": "corp-datalake-redshift"}]},
            "corp-datalake-redshift",
            id="role",
        ),
        pytest.param(
            "stepfunctions list-state-machines",
            {"stateMachines": [{"name": "corp-datalake-pipeline"}]},
            "corp-datalake-pipeline",
            id="step-functions",
        ),
        pytest.param(
            "glue get-databases",
            {"DatabaseList": [{"Name": "corp_datalake_gold"}]},
            "corp_datalake_gold",
            id="banco-glue",
        ),
        pytest.param(
            "athena list-work-groups",
            {"WorkGroups": [{"Name": PROJETO}, {"Name": "primary"}]},
            f"Workgroup do Athena: {PROJETO}",
            id="workgroup-athena",
        ),
        pytest.param(
            "athena list-work-groups",
            {"WorkGroups": [{"Name": "corp-datalake-dbt"}]},
            "corp-datalake-dbt",
            id="workgroup-athena-dbt",
        ),
    ],
)
def test_cada_recurso_que_sobra_da_um_e_aparece_na_saida(aws, chave, resposta, esperado):
    aws.definir({chave: resposta})

    feito = aws.verificar()

    assert feito.returncode == 1, feito.stdout + feito.stderr
    assert esperado in feito.stdout.replace("\r", "")
    assert "REMOCAO_OK" not in feito.stdout + feito.stderr


def test_lista_todas_as_sobras_e_diz_que_o_redshift_custa_por_hora(aws):
    aws.definir(
        {
            "redshift-serverless list-workgroups": {"workgroups": [{"workgroupName": PROJETO}]},
            "redshift-serverless list-namespaces": {"namespaces": [{"namespaceName": PROJETO}]},
            "iam list-roles": {
                "Roles": [{"RoleName": "corp-datalake-dbt"}, {"RoleName": "corp-datalake-analyst"}]
            },
        }
    )

    feito = aws.verificar()

    assert feito.returncode == 1
    assert feito.stdout.count("único recurso do projeto com custo por hora") == 2
    assert "Role do IAM: corp-datalake-dbt" in feito.stdout
    assert "Role do IAM: corp-datalake-analyst" in feito.stdout
    assert "Recursos que sobraram do projeto corp-datalake: 4" in feito.stdout


def test_tag_de_segredo_nao_apagado_ainda_conta(aws):
    aws.definir(
        {
            "secretsmanager list-secrets": {
                "SecretList": [
                    {
                        "Name": "outro-apagado",
                        "ARN": "arn:outro",
                        "DeletedDate": "2026-11-07T00:00:00Z",
                    }
                ]
            },
            "resourcegroupstaggingapi get-resources": {
                "ResourceTagMappingList": [_recurso_com_tag(ARN_SEGREDO)]
            },
        }
    )

    feito = aws.verificar()

    assert feito.returncode == 1
    assert ARN_SEGREDO in feito.stdout


# O projeto


def test_projeto_vem_da_variavel(aws):
    aws.definir(
        {
            "iam list-roles": {
                "Roles": [{"RoleName": "corp-datalake-dbt"}, {"RoleName": "meu-lake-dbt"}]
            },
            "glue get-databases": {"DatabaseList": [{"Name": "meu_lake_gold"}]},
        }
    )

    feito = aws.verificar(PROJETO="meu-lake")

    assert feito.returncode == 1
    assert "meu-lake-dbt" in feito.stdout
    assert "meu_lake_gold" in feito.stdout
    assert "corp-datalake-dbt" not in feito.stdout


def test_projeto_vem_do_argumento(aws):
    aws.definir({"iam list-roles": {"Roles": [{"RoleName": "meu-lake-dbt"}]}})

    feito = aws.verificar("meu-lake")

    assert feito.returncode == 1
    assert "meu-lake-dbt" in feito.stdout


@pytest.mark.parametrize("projeto", ["Com Espaco", "x'] || `true`", "*", "-a"])
def test_projeto_invalido_da_dois_sem_chamar_o_aws(aws, projeto):
    feito = aws.verificar(PROJETO=projeto)

    assert feito.returncode == 2
    assert "REMOCAO_OK" not in feito.stdout + feito.stderr
    assert aws.chamadas() == []


# Falhas


@pytest.mark.parametrize("chave", sorted(VAZIAS))
def test_falha_em_qualquer_consulta_da_dois(aws, chave):
    mensagem = "An error occurred (AccessDeniedException): sem permissão"
    aws.definir(falhas={chave: {"codigo": 254, "mensagem": mensagem}})

    feito = aws.verificar()

    assert feito.returncode == 2, feito.stdout + feito.stderr
    assert "REMOCAO_OK" not in feito.stdout + feito.stderr
    assert mensagem in feito.stderr
    assert "código 254" in feito.stderr
    assert "NÃO foi verificada" in feito.stderr


@pytest.mark.parametrize(
    ("codigo", "mensagem"),
    [
        (253, "Unable to locate credentials"),
        (255, "An error occurred (ExpiredToken): the token has expired"),
        (127, "aws: command not found"),
    ],
)
def test_aws_sem_credenciais_ou_ausente_da_dois(aws, codigo, mensagem):
    aws.definir(falhas={"*": {"codigo": codigo, "mensagem": mensagem}})

    feito = aws.verificar()

    assert feito.returncode == 2
    assert "REMOCAO_OK" not in feito.stdout + feito.stderr


def test_falha_vence_uma_sobra_ja_encontrada(aws):
    aws.definir(
        {"iam list-roles": {"Roles": [{"RoleName": "corp-datalake-dbt"}]}},
        falhas={"athena list-work-groups": {"codigo": 254, "mensagem": "AccessDenied"}},
    )

    feito = aws.verificar()

    assert feito.returncode == 2


# O arquivo


def test_script_usa_lf_e_as_opcoes_do_contrato():
    corpo = SCRIPT.read_bytes()

    assert b"\r" not in corpo
    assert corpo.startswith(b"#!/usr/bin/env bash\n")
    assert b"set -euo pipefail\n" in corpo
