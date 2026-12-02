-- Remaining function-level mismatches that show up in ad-hoc warehouse SQL.

SELECT
    DATEADD(week, 1, created_at) AS next_iso_week,
    DIV0(revenue, NULLIF(units, 0)) AS avg_price,
    OBJECT_CONSTRUCT('id', id, 'email', email) AS payload,
    ARRAY_CONSTRUCT(1, 2, 3) AS tags
FROM accounts
WHERE "AccountName" IS NOT NULL;

SELECT value
FROM TABLE(SPLIT_TO_TABLE(csv_line, '|'));

SELECT id, parent_id
FROM org_chart
START WITH parent_id IS NULL
CONNECT BY PRIOR id = parent_id;
