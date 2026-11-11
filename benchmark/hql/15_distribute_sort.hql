SELECT user_id, amount FROM orders DISTRIBUTE BY user_id SORT BY amount;
