{{
  config(
    materialized='incremental',
    unique_key='order_id',
    incremental_strategy='merge'
  )
}}

{# Latest order row per id. HASH + DATEDIFF + QUALIFY are silent Databricks diffs. #}

with orders as (
    select * from {{ source('raw', 'orders') }}
),

customers as (
    select * from {{ ref('stg_customers') }}
)

select
    o.order_id,
    o.customer_id,
    c.email,
    HASH(o.order_id, o.customer_id, c.email) as row_hash,
    DATEDIFF(month, o.created_at, current_date()) as tenure_months,
    IFF(o.status = 'completed', 1, 0) as is_completed
from orders o
inner join customers c
    on o.customer_id = c.customer_id
qualify row_number() over (partition by o.order_id order by o.updated_at desc) = 1
{% if is_incremental() %}
where o.updated_at > (select max(updated_at) from {{ this }})
{% endif %}
