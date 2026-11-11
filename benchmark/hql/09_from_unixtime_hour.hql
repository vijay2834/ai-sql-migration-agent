SELECT from_unixtime(ts, 'yyyy-MM-dd HH') AS hr, count(*) AS n FROM events GROUP BY from_unixtime(ts, 'yyyy-MM-dd HH');
