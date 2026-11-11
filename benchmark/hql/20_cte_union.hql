WITH a AS (SELECT user_id FROM orders WHERE amount > 100), b AS (SELECT user_id FROM events WHERE event_type = 'alpha') SELECT user_id FROM a UNION ALL SELECT user_id FROM b;
