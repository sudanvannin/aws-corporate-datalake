"""Configuração do Superset local. Os segredos vêm só do ambiente."""

import os

# Sem valor padrão: sem a variável, o Superset não inicia.
SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]

# O diretório fica em um volume nomeado, e nenhum outro serviço é necessário.
SQLALCHEMY_DATABASE_URI = "sqlite:////app/superset_home/superset.db"
