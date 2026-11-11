-- legacy Hive ETL: daily store sales rollup
SET hive.exec.dynamic.partition=true;
SET mapreduce.job.queuename=etl;

INSERT OVERWRITE TABLE sales_daily PARTITION (dt='2024-01-01')
SELECT store, sum(amt * qty) AS total
FROM sales
WHERE dt = '2024-01-01'
GROUP BY store;

SELECT t.tag, count(DISTINCT o.user_id) AS buyers, collect_set(o.city) AS cities
FROM orders o LATERAL VIEW explode(o.tags) t AS tag
WHERE o.dt = '2024-01-01'
GROUP BY t.tag;
