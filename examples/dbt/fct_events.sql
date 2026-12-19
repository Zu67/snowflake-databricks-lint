{{
  config(
    materialized='incremental',
    unique_key=['id', 'dt'],
    incremental_strategy='merge',
    cluster_by=['dt']
  )
}}

{# Latest event per id. HASH + DATEDIFF + colon-path + QUALIFY are silent diffs. #}

{% set payload_cols = ['user', 'device', 'geo'] %}

-- Staging extract; HASH() in this comment must not fire
with events as (
    select * from {{ source('raw', 'events') }}
),

customers as (
    select * from {{ ref('stg_customers') }}
)

select
    e.id,
    e.dt,
    HASH({{ ref('stg_customers') }}.id, e.payload:user.email::string) as row_hash,
    DATEDIFF(month, {{ source('raw', 'events') }}.first_seen, current_date()) as tenure_months,
    IFF({{ is_incremental() }}, e.payload:user.status::string, 'backfill') as status,
    NVL({{ ref('stg_customers') }}.email, e.payload:user.email::string) as email,
    f.value as item,
    {% for col in payload_cols %}
    e.payload:{{ col }}.id::string as {{ col }}_id{% if not loop.last %},{% endif %}
    {% endfor %}
from events e
inner join customers c
    on e.customer_id = c.customer_id,
    lateral flatten(input => e.payload:items) f
qualify row_number() over (
    partition by e.id
    order by e.updated_at desc
) = 1
{% if is_incremental() %}
where e.updated_at > (select max(updated_at) from {{ this }})
{% endif %}
/* FLATTEN / QUALIFY in a block comment must not fire */
