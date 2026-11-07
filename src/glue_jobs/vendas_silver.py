"""Entrada do job Glue: só lê os argumentos e chama `datalake.vendas_spark`."""

import sys

from awsglue.utils import getResolvedOptions

from datalake.vendas_spark import ARGUMENTOS, main

if __name__ == "__main__":
    main(getResolvedOptions(sys.argv, list(ARGUMENTOS)))
