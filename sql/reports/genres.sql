-- How each genre is represented in the popular list on the report date.
SELECT g.name                            AS "genre",
       COUNT(*)                          AS "movies",
       ROUND(AVG(s.popularity_rank))     AS "avg rank",
       ROUND(AVG(s.vote_average), 2)     AS "avg rating"      -- AVG ignores NULL (unrated)
FROM movie_snapshots s
JOIN movie_genres mg ON mg.movie_id = s.movie_id
JOIN genres g        ON g.genre_id = mg.genre_id
WHERE s.snapshot_date = :report_date
GROUP BY g.name
ORDER BY COUNT(*) DESC, g.name
LIMIT 10;
