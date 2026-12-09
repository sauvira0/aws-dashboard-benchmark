SELECT a.region_id, COUNT(*) AS line_count, SUM(s.net_cents) AS net_cents
FROM {sales} s
JOIN {accounts} a ON a.account_id = s.account_id
WHERE s.sale_day >= {start_day} AND s.sale_day < {end_day}
  AND s.stage_id = 1
GROUP BY a.region_id
ORDER BY a.region_id
