-- LATERAL FLATTEN is the usual Snowflake unnest.
SELECT
    o.order_id,
    f.value:sku::STRING AS sku,
    f.value:qty::NUMBER AS qty
FROM orders o,
    LATERAL FLATTEN(input => o.line_items) f;
