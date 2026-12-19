{{ config(materialized='table') }}

select
    order_id,
    {{ cents_to_dollars('amount') }} as amount,
    EQUAL_NULL(sku, lag(sku) over (partition by order_id order by seq)) as same_sku,
    f.value as item
from {{ ref('stg_orders') }} o,
    lateral flatten(input => o.items) f
{% if target.name == 'prod' %}
where o.is_live
{% else %}
where o.is_live or o.is_shadow
{% endif %}
