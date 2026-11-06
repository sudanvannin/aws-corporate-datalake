import boto3
from moto import mock_aws


@mock_aws
def test_grava_e_le_objeto_no_s3():
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket="bucket-de-teste")

    s3.put_object(Bucket="bucket-de-teste", Key="smoke.txt", Body=b"conteudo")

    resposta = s3.get_object(Bucket="bucket-de-teste", Key="smoke.txt")
    assert resposta["Body"].read() == b"conteudo"
