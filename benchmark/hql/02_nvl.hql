SELECT id, nvl(amount, 0) AS amount, nvl(city, 'unknown') AS city FROM orders;
