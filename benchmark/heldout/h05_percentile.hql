SELECT city, percentile_approx(amount, 0.5) AS median_amt FROM orders GROUP BY city;
