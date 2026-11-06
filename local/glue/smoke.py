import sys
import tempfile

from pyspark.sql import SparkSession

LINHAS_ESPERADAS = 3


def main():
    spark = SparkSession.builder.appName("glue-smoke").getOrCreate()
    try:
        with tempfile.TemporaryDirectory() as diretorio:
            caminho = f"file://{diretorio}/smoke"
            dados = [(1, "a"), (2, "b"), (3, "c")]
            spark.createDataFrame(dados, ["id", "valor"]).write.parquet(caminho)
            linhas = spark.read.parquet(caminho).count()
    finally:
        spark.stop()

    if linhas != LINHAS_ESPERADAS:
        print(f"GLUE_SMOKE_FALHOU linhas={linhas}", file=sys.stderr)
        return 1

    print(f"GLUE_SMOKE_OK linhas={linhas}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
