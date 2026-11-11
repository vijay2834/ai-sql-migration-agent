SELECT t.tag, count(DISTINCT o.user_id) AS users FROM orders o LATERAL VIEW explode(o.tags) t AS tag GROUP BY t.tag;
