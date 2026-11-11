INSERT OVERWRITE TABLE sales_daily PARTITION (dt='2024-01-02') SELECT store, sum(amt * qty) AS total FROM sales WHERE dt = '2024-01-02' GROUP BY store;
