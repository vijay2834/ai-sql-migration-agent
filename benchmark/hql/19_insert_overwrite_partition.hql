SET hive.exec.dynamic.partition=true;
INSERT OVERWRITE TABLE sales_daily PARTITION (dt='2024-01-01')
SELECT store, sum(amt) AS total FROM sales WHERE dt = '2024-01-01' GROUP BY store;
