SELECT
  tag,
  COUNT(DISTINCT o.user_id) AS buyers,
  ARRAY_AGG(DISTINCT o.city IGNORE NULLS) AS cities
FROM orders AS o
CROSS JOIN UNNEST(o.tags) AS tag
WHERE
  o.dt = '2024-01-01'
GROUP BY
  tag;
