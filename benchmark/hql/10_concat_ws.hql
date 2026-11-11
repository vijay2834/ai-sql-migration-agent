SELECT user_id, concat_ws('|', name, segment) AS label FROM users;
