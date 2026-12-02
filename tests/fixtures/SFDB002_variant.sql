SELECT
    payload:customer.id::STRING AS customer_id,
    GET_PATH(payload, 'items[0].sku') AS first_sku
FROM events;
