-- Physical design that looks portable and is not: TRANSIENT, CLUSTER BY,
-- AUTOINCREMENT, CLONE, DYNAMIC TABLE, JavaScript UDF.

CREATE TRANSIENT TABLE fact.clicks (
    click_id NUMBER IDENTITY(1, 1),
    user_id STRING,
    clicked_at TIMESTAMP_TZ
)
CLUSTER BY (clicked_at);

CREATE TABLE fact.clicks_yesterday CLONE fact.clicks AT (TIMESTAMP => '2024-01-01');

CREATE DYNAMIC TABLE mart.clicks_hourly
    TARGET_LAG = '15 minutes'
    WAREHOUSE = compute_wh
AS
    SELECT DATE_TRUNC('hour', clicked_at) AS hour, COUNT(*) AS clicks
    FROM fact.clicks
    GROUP BY 1;

CREATE FUNCTION js_bucket(x FLOAT)
    RETURNS FLOAT
    LANGUAGE JAVASCRIPT
    AS 'return Math.floor(X / 10);';

SELECT * EXCLUDE (user_id) FROM fact.clicks;
SELECT TOP 20 * FROM fact.clicks ORDER BY clicked_at;

SELECT SEQ8() AS n
FROM TABLE(GENERATOR(ROWCOUNT => 10));
