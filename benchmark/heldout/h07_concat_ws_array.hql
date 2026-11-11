SELECT user_id, concat_ws(',', collect_set(item)) AS items FROM orders GROUP BY user_id;
