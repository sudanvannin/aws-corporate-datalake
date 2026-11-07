{# Em decimal(18,6), o produto com cotacao_venda, decimal(13,5), cabe em decimal(31,11), abaixo do limite de 38. #}
{% macro valor_em_brl(valor, cambio) -%}
  cast(round(cast({{ valor }} as decimal(18, 6)) * {{ cambio }}, 2) as decimal(18, 2))
{%- endmacro %}
