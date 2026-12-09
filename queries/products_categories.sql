SELECT p.category_id, COUNT(*) AS line_count, SUM(s.net_cents) AS net_cents
FROM {sales} s
JOIN {products} p ON p.product_id = s.product_id
WHERE s.sale_day >= {start_day} AND s.sale_day < {end_day}
  AND s.stage_id = 1
GROUP BY p.category_id
ORDER BY p.category_id
