# 0001. Armazenamento e catálogo da fase 3

- Status: aceito
- Data: 2026-11-07

## Contexto
A fase 3 leva o AdventureWorks e o câmbio do Banco Central até consultas no Athena. O orçamento é de US$ 1 por mês, o ambiente é destruído ao fim de cada sessão e os dados precisam poder ser recriados da origem. O limite por consulta no Athena é de 100 MB.

O AdventureWorks é um conjunto estático: não há cargas incrementais nem CDC. Cada arquivo tem no máximo 14 MB. O PTAX é pequeno e chega por janela de datas.

## Decisão
1. **Origem fixada:** os arquivos do AdventureWorks vêm do repositório `microsoft/sql-server-samples`, no commit `1346b94fab23bfa7edfdb32afae52282ddc3bfaa`, para que a mesma carga traga sempre os mesmos bytes.
2. **Raw imutável por data de carga:** a raw guarda o arquivo original, em caminho determinado pela fonte e pelo `load_date`. Repetir a carga na mesma data sobrescreve o mesmo objeto.
3. **Silver como Parquet simples, sem Iceberg:** cada tabela pequena é um único objeto Parquet, trocado por inteiro. O `PutObject` no S3 é atômico, e o leitor nunca vê uma escrita pela metade.
4. **Catálogo sem crawler:** a transformação registra as tabelas no Glue Data Catalog a partir do próprio contrato. O banco é criado pelo Terraform.
5. **Menos PII:** `Person`, `Password`, `CreditCard`, `EmailAddress` e `PersonPhone` ficam fora da ingestão. Colunas sensíveis das tabelas ingeridas, como `NationalIDNumber`, não entram na silver.

## Alternativas consideradas
| Opção | Prós | Contras | Custo estimado |
|---|---|---|---|
| Parquet simples, um objeto por tabela (escolhida) | Simples, atômico e barato | Sem time travel; troca a tabela inteira | Centavos em S3 |
| Apache Iceberg | Transações, evolução de schema e time travel | Metadados e manutenção sem benefício em dados estáticos e recriáveis | Centavos, mais complexidade |
| Crawler do Glue sob demanda | Descobre o schema sozinho | Pode inferir tipos errados e cobra DPU por execução | US$ 0,44 por DPU-hora |
| Baixar de `master` | Sempre atual | A mesma carga pode mudar sem aviso | Nenhum |

## Consequências
- Reprocessar é repetir a carga: não há lógica de merge.
- Duas execuções simultâneas da mesma tabela terminam com o resultado de uma delas, completo. Como a entrada é a mesma, o resultado também é.
- A raw guarda as colunas sensíveis das tabelas ingeridas. Os dados são fictícios, e a role `analyst` não lê a raw.
- A quarentena fica no bucket silver e guarda a linha original rejeitada, inclusive colunas sensíveis, porque sem ela não há diagnóstico. Por isso, a role `analyst` não pode ler `_quarentena/`. As tabelas do catálogo não apontam para essa pasta.
- Se o projeto ganhar fontes transacionais ou tabelas grandes, esta decisão precisa ser revista.

## Critérios de verificação
- O código da ingestão só monta URLs com o commit fixado.
- Uma segunda carga com o mesmo `load_date` deixa um único objeto, com o mesmo conteúdo.
- Nenhum recurso `aws_glue_crawler` existe em `infra/terraform/`.
- As tabelas da silver não têm as colunas marcadas como sensíveis no contrato.
- A política da role `analyst` nega `s3:GetObject` em `_quarentena/*`.
