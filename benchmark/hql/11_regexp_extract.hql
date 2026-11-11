SELECT regexp_extract(page_url, 'id=([0-9]+)', 1) AS product_id, count(*) AS views FROM events GROUP BY regexp_extract(page_url, 'id=([0-9]+)', 1);
