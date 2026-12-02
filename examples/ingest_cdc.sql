-- Snowflake ingestion + CDC + scheduled refresh. None of STREAM / TASK / STAGE
-- exist as SQL objects on Databricks; map to Auto Loader, CDF, and Jobs.

CREATE STAGE landing_orders URL = 's3://acme-landing/orders/';

CREATE PIPE orders_pipe AS
    COPY INTO raw.orders FROM @landing_orders FILE_FORMAT = (TYPE = PARQUET);

CREATE STREAM raw.orders_stream ON TABLE raw.orders APPEND_ONLY = TRUE;

CREATE TASK curate_orders
    WAREHOUSE = compute_wh
    SCHEDULE = 'USING CRON 0/15 * * * * UTC'
    AS
        INSERT INTO curated.orders
        SELECT *
        FROM raw.orders_stream
        WHERE METADATA$ACTION = 'INSERT';

SELECT *
FROM raw.orders AT (TIMESTAMP => DATEADD(hour, -1, CURRENT_TIMESTAMP()));

SELECT * FROM TABLE(RESULT_SCAN(LAST_QUERY_ID()));
