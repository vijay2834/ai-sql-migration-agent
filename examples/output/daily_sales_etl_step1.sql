DELETE FROM sales_daily
WHERE
  dt = '2024-01-01';
INSERT INTO sales_daily
SELECT
  store,
  SUM(amt * qty) AS total,
  '2024-01-01' AS dt
FROM sales
WHERE
  dt = '2024-01-01'
GROUP BY
  store;
