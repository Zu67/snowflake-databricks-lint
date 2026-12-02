-- Type-2 customer dimension. HASH as a change fingerprint and EQUAL_NULL for
-- null-safe email matching are both silent wrong-answer risks on Databricks.

CREATE SEQUENCE customer_sk_seq START = 1 INCREMENT = 1;

CREATE TABLE dim.customer (
    customer_sk NUMBER AUTOINCREMENT,
    customer_id STRING,
    email STRING,
    row_hash NUMBER,
    valid_from TIMESTAMP_NTZ,
    valid_to TIMESTAMP_NTZ,
    is_current BOOLEAN
);

MERGE INTO dim.customer t
USING (
    SELECT
        customer_id,
        email,
        HASH(customer_id, email, status) AS row_hash
    FROM staging.customers
    QUALIFY ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY updated_at DESC) = 1
) s
    ON t.customer_id = s.customer_id AND t.is_current
WHEN MATCHED AND NOT EQUAL_NULL(t.row_hash, s.row_hash) THEN UPDATE SET
    t.valid_to = CURRENT_TIMESTAMP(),
    t.is_current = FALSE
WHEN NOT MATCHED THEN INSERT (
    customer_sk, customer_id, email, row_hash, valid_from, valid_to, is_current
) VALUES (
    customer_sk_seq.NEXTVAL, s.customer_id, s.email, s.row_hash,
    CURRENT_TIMESTAMP(), NULL, TRUE
);
