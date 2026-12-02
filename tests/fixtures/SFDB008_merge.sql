MERGE INTO dim_customer t
USING staged_customer s
    ON t.customer_id = s.customer_id
WHEN MATCHED AND s.deleted THEN DELETE
WHEN MATCHED THEN UPDATE SET t.email = s.email, t.updated_at = s.updated_at
WHEN NOT MATCHED THEN INSERT (customer_id, email, updated_at)
    VALUES (s.customer_id, s.email, s.updated_at);
