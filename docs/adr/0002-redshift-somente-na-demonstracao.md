# 0002. Redshift só na demonstração

- Status: aceito
- Data: 2026-11-07

## Contexto
O README prevê o Redshift Serverless só na demonstração, fixado em 4 RPU e apagado no mesmo dia. O orçamento é de US$ 1 por mês, e o alerta de orçamento só avisa: ele não bloqueia. Cada RPU-hora custa US$ 0,36 em `us-east-1`, com cobrança mínima de 60 segundos por uso, o que dá US$ 1,44 por hora em 4 RPU. O projeto não tem VPC própria nem NAT, e os dados da gold ficam no S3.

## Decisão
1. **Desligado por padrão:** `redshift_enabled` começa em `false`. Sem ela, nenhum recurso do Redshift existe.
2. **Duas travas:** `max_capacity = 4`, pela variável `redshift_max_capacity`, é o teto de capacidade. A documentação não informa o valor mínimo aceito: se a AWS recusar 4, o `apply` falha sem criar o workgroup, e a escolha de um valor maior fica com o usuário. Um limite diário de 2 RPU-hora, com ação `deactivate`, desliga o workgroup quando a AWS detecta o limite. O gasto esperado por dia fica perto de US$ 0,72, mas esse valor não é garantido, porque a verificação é periódica.
3. **Sem rede nova:** o workgroup usa a VPC padrão da conta, por `data source`, sem acesso público, sem NAT e com `enhanced_vpc_routing` desligado. O acesso é pela Data API ou pelo Query Editor v2.
4. **Senha gerenciada:** `manage_admin_password = true`. A senha fica no Secrets Manager, gerenciada pelo Redshift, e nunca passa pelo Terraform, pelo state ou pelo shell.
5. **Dados pela gold no catálogo:** um schema externo sobre o banco gold do Glue e tabelas locais criadas a partir dele, sem cópia manual de caminhos do S3.

## Alternativas consideradas
| Opção | Prós | Contras | Custo estimado |
|---|---|---|---|
| Serverless com teto e limite de uso (escolhida) | Sem custo parado e com gasto diário contido | Exige VPC padrão com 3 subnets em zonas diferentes | Perto de US$ 0,72 por dia de demonstração, sem garantia |
| Cluster provisionado | Previsível | Cobra enquanto existir | A partir de cerca de US$ 0,25 por hora |
| Senha em variável do Terraform | Sem Secrets Manager | Senha em texto no state | Nenhum |
| Secrets Manager gerenciado (escolhida) | Senha fora do state e do shell | Serviço novo, com cobrança proporcional | Menos de US$ 0,02 por dia |
| `COPY` da gold | Sem Spectrum | Precisa conhecer os caminhos com UUID do `dbt-athena` | Sem custo adicional |
| Schema externo com CTAS (escolhida) | Usa o catálogo, sem caminhos | Spectrum cobra por dados lidos | US$ 5 por TB; a gold tem poucos MB |

## Consequências
- A demonstração exige ligar a variável, aplicar, rodar e desligar. O README e o roteiro de operação trazem os passos.
- Se a conta não tiver VPC padrão, o `apply` com `redshift_enabled = true` falha, e isso precisa de nova decisão.
- O limite de uso é verificado pela AWS periodicamente, então o gasto pode passar um pouco do limite. Apagar no mesmo dia continua obrigatório.
- O Secrets Manager entra na stack só para esta senha, sem chave KMS própria.

## Critérios de verificação
- `tests/` confere que todos os recursos do Redshift têm `count` condicionado a `redshift_enabled`, com `false` como padrão.
- O workgroup tem `base_capacity = 4`, `max_capacity` de `redshift_max_capacity` com padrão 4, `publicly_accessible = false` e `enhanced_vpc_routing = false`.
- O limite de uso é diário, de 2 RPU-hora, com `deactivate`.
- O namespace usa `manage_admin_password = true` e não tem `admin_user_password`.
- Nenhum recurso `aws_vpc`, `aws_subnet` ou `aws_nat_gateway` existe em `infra/terraform/`.
- Depois da demonstração, `scripts/verificar-remocao.sh` termina com código 0.
