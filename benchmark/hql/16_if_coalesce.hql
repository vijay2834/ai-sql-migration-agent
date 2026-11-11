SELECT id, if(amount IS NULL, 0, amount * 1.1) AS adj, coalesce(city, 'na') AS c FROM orders;
