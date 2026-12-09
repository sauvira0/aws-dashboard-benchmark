SELECT a.segment_id, COUNT(*) AS line_count, SUM(s.net_cents) AS net_cents
FROM {sales} s
JOIN {accounts} a ON a.account_id = s.account_id
WHERE s.sale_day >= {start_day} AND s.sale_day < {end_day}
  AND s.stage_id IN (2, 3)
GROUP BY a.segment_id
ORDER BY a.segment_id
