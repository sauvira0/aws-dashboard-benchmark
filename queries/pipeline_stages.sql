SELECT s.stage_id, COUNT(*) AS line_count, SUM(s.net_cents) AS net_cents
FROM {sales} s
WHERE s.sale_day >= {start_day} AND s.sale_day < {end_day}
GROUP BY s.stage_id
ORDER BY s.stage_id
