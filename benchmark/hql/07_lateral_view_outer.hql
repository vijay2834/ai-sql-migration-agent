SELECT o.id, t.tag FROM orders o LATERAL VIEW OUTER explode(o.tags) t AS tag;
