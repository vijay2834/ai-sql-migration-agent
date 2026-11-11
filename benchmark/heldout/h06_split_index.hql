SELECT split(page_url, '\\?')[0] AS path, count(*) AS n FROM events GROUP BY split(page_url, '\\?')[0];
