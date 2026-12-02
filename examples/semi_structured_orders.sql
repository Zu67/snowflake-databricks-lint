-- Line-item explosion from a VARIANT payload. FLATTEN's SEQ/KEY/PATH/INDEX/THIS
-- columns and colon-path + :: casts are the usual Snowflake shape.

CREATE TRANSIENT TABLE staging.orders_raw (
    ingested_at TIMESTAMP_LTZ,
    payload VARIANT
);

COPY INTO staging.orders_raw
FROM @landing/orders/
FILE_FORMAT = (TYPE = JSON STRIP_OUTER_ARRAY = TRUE);

SELECT
    o.payload:order_id::STRING AS order_id,
    o.payload:customer.id::STRING AS customer_id,
    f.seq AS line_seq,
    f.value:sku::STRING AS sku,
    f.value:qty::NUMBER AS qty,
    GET_PATH(f.value, 'price.amount')::NUMBER(12, 2) AS amount,
    CONVERT_TIMEZONE('UTC', 'America/New_York', o.ingested_at) AS ingested_et
FROM staging.orders_raw o,
    LATERAL FLATTEN(input => o.payload:items, outer => TRUE) f
WHERE o.payload:channel::STRING ILIKE ANY ('%web%', '%app%');
