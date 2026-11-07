# A tag 6.1.0 traz Python 3.10, e duckdb 2.0.0 exige 3.11 ou mais. Esta é a mesma versão do
# Superset, publicada com Python 3.12. O digest fixa a imagem, porque a tag já foi republicada.
FROM apache/superset:6.1.0-py312@sha256:477b16cf3c28bf573e6686605564bf1c680b5febac50c036d49566f5e59c4ca9

# O venv da imagem pertence ao root.
USER root

# PyAthena 3.x, porque a linha 4 exige Python 3.11 e SQLAlchemy 2 no extra, e o Superset 6.1 usa o 1.4.
# duckdb é a mesma versão do dbt (requirements-dbt.txt), e boto3, a de requirements-dev.txt.
RUN uv pip install --python /app/.venv/bin/python --no-cache \
    duckdb==2.0.0 \
    duckdb-engine==0.17.0 \
    "PyAthena[sqlalchemy]==3.40.0" \
    boto3==1.43.126

COPY superset_config.py /app/pythonpath/superset_config.py
COPY provisionar.sh /app/provisionar.sh

USER superset

CMD ["bash", "/app/provisionar.sh"]
