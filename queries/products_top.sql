SELECT s.product_id, SUM(s.net_cents) AS net_cents
FROM {sales} s
WHERE s.sale_day >= {start_day} AND s.sale_day < {end_day}
  AND s.stage_id = 1
GROUP BY s.product_id
ORDER BY net_cents DESC, s.product_id
LIMIT 20
