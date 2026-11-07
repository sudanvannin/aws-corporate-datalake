{% test contagem_esperada(model, esperado) %}
select linhas
from (select count(*) as linhas from {{ model }}) as contagem
where linhas <> {{ esperado }}
{% endtest %}
