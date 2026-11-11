SELECT city, count(*) AS n, sum(amount) AS revenue FROM orders GROUP BY city;
