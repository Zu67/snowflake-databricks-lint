CREATE DYNAMIC TABLE sales_dt
    TARGET_LAG = '5 minutes'
    WAREHOUSE = compute_wh
AS
    SELECT date_trunc('day', ts) AS d, COUNT(*) AS n FROM events GROUP BY 1;
