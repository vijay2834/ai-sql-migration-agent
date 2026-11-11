SELECT o.id, t.tag FROM orders o LATERAL VIEW explode(o.tags) t AS tag;
