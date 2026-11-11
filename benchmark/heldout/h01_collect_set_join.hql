SELECT u.segment, collect_set(o.city) AS cities FROM orders o JOIN users u ON o.user_id = u.user_id GROUP BY u.segment;
