SELECT t.tag, sum(o.amount) AS rev FROM orders o LATERAL VIEW explode(o.tags) t AS tag WHERE o.amount > 10 GROUP BY t.tag;
