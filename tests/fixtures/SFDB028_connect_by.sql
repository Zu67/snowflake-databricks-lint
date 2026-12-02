SELECT id, parent_id, LEVEL
FROM org_chart
START WITH parent_id IS NULL
CONNECT BY PRIOR id = parent_id;
