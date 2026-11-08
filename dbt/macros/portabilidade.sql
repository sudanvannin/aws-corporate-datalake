{# O que difere entre DuckDB e Trino fica aqui. Os modelos não conhecem o dialeto. #}

{% macro sequencia_de_datas(inicio, fim) %}
  {{ return(adapter.dispatch('sequencia_de_datas')(inicio, fim)) }}
{% endmacro %}

{% macro duckdb__sequencia_de_datas(inicio, fim) %}
  (
    select cast(unnest(generate_series(date '{{ inicio }}', date '{{ fim }}', interval 1 day)) as date) as data
  ) as datas
{% endmacro %}

{% macro athena__sequencia_de_datas(inicio, fim) %}
  unnest(sequence(date '{{ inicio }}', date '{{ fim }}', interval '1' day)) as datas (data)
{% endmacro %}

{% macro dia_semana_iso(coluna) %}
  {{ return(adapter.dispatch('dia_semana_iso')(coluna)) }}
{% endmacro %}

{% macro duckdb__dia_semana_iso(coluna) %}isodow({{ coluna }}){% endmacro %}

{% macro athena__dia_semana_iso(coluna) %}day_of_week({{ coluna }}){% endmacro %}

{# Verdadeiro se o texto inteiro casar com o padrão, que já traz ^ e $. #}
{% macro casa_padrao(texto, padrao) %}
  {{ return(adapter.dispatch('casa_padrao')(texto, padrao)) }}
{% endmacro %}

{% macro duckdb__casa_padrao(texto, padrao) %}regexp_matches({{ texto }}, '{{ padrao }}'){% endmacro %}

{% macro athena__casa_padrao(texto, padrao) %}regexp_like({{ texto }}, '{{ padrao }}'){% endmacro %}
