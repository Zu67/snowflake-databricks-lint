COPY INTO fact_orders
FROM @landing/orders/
FILE_FORMAT = (TYPE = PARQUET);
