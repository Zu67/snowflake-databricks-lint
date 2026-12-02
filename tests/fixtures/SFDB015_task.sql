CREATE TASK refresh_agg
    WAREHOUSE = compute_wh
    SCHEDULE = 'USING CRON 0 * * * * UTC'
AS
    INSERT INTO agg SELECT * FROM src;
