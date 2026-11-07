import os

import pytest


@pytest.fixture(autouse=True)
def credenciais_falsas(monkeypatch):
    """Isola os testes das credenciais e da configuração da AWS do host."""
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    # Com o endpoint definido no host, o boto3 passaria longe do moto.
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)
    # O boto3 ignora estes caminhos por não serem arquivos, e não lê ~/.aws.
    monkeypatch.setenv("AWS_CONFIG_FILE", os.devnull)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", os.devnull)
