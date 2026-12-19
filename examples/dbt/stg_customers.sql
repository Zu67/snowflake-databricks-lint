{{ config(materialized='view') }}

{% set payment_methods = ['credit_card', 'coupon', 'bank_transfer'] %}

select
    id as customer_id,
    email,
    {% for method in payment_methods %}
    sum(case when payment_method = '{{ method }}' then amount else 0 end) as {{ method }}_amount,
    {% endfor %}
    DIV0(sum(amount), count(*)) as avg_amount,
    payload:email::string as email_from_json
from {{ source('jaffle', 'customers') }}
{# Jinja comment should not produce SFDB000 #}
group by 1, 2, payload:email::string
