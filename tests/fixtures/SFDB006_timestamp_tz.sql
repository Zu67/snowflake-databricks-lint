CREATE TABLE events (
    event_ts TIMESTAMP_TZ
);
SELECT TO_TIMESTAMP_TZ(raw_ts) FROM staging;
