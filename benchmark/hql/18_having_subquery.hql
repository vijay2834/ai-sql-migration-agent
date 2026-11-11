SELECT city, avg_amt FROM (SELECT city, avg(amount) AS avg_amt FROM orders GROUP BY city) x WHERE avg_amt > 50;
