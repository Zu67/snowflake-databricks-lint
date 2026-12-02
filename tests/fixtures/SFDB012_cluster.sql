CREATE TABLE fact_orders (
    order_id NUMBER,
    order_date DATE
)
CLUSTER BY (order_date);
