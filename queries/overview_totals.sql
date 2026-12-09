SELECT COUNT(*) AS line_count, SUM(s.net_cents) AS net_cents
FROM {sales} s
WHERE s.sale_day >= {start_day} AND s.sale_day < {end_day}
  AND s.stage_id = 1
