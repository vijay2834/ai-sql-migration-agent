SELECT user_id, size(collect_list(item)) AS n_items FROM orders GROUP BY user_id;
