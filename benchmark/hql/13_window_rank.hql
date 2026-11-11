SELECT user_id, id, amount, row_number() OVER (PARTITION BY user_id ORDER BY amount DESC, id) AS rn FROM orders;
