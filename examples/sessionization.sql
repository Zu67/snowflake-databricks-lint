-- Typical web-analytics sessionization written for Snowflake.
-- QUALIFY, IFF, DATEDIFF(month, ...), HASH, and implicit NULL ordering all show up
-- in production models like this.

WITH events AS (
    SELECT
        user_id,
        event_ts,
        event_name,
        IFF(event_name IN ('page_view', 'click'), 1, 0) AS is_engagement
    FROM raw.web_events
    WHERE event_ts >= DATEADD(day, -30, CURRENT_TIMESTAMP())
),
ranked AS (
    SELECT
        user_id,
        event_ts,
        event_name,
        is_engagement,
        HASH(user_id, event_name, event_ts) AS event_sk
    FROM events
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY user_id, DATE_TRUNC('day', event_ts)
        ORDER BY event_ts DESC
    ) <= 50
)
SELECT
    user_id,
    COUNT(*) AS events,
    SUM(is_engagement) AS engagements,
    DATEDIFF(month, MIN(event_ts), MAX(event_ts)) AS active_months,
    MAX(event_sk) AS sample_sk
FROM ranked
GROUP BY user_id
ORDER BY events DESC;
