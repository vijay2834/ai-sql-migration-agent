SELECT u.segment, count(o.id) AS orders FROM orders o JOIN users u ON o.user_id = u.user_id GROUP BY u.segment;
