SELECT id, CASE WHEN amount > 100 THEN 'high' WHEN amount > 20 THEN 'mid' ELSE 'low' END AS band FROM orders;
