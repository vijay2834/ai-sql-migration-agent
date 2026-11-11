SELECT to_date(from_unixtime(ts)) AS d, count(*) AS n FROM events GROUP BY to_date(from_unixtime(ts));
