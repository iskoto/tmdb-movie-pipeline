-- Movies whose popularity rank changed most between the comparison date and the report date.
-- Positive change = climbed (a smaller rank number is more popular).
WITH now AS (
    SELECT movie_id, popularity_rank FROM movie_snapshots WHERE snapshot_date = :report_date
), before AS (
    SELECT movie_id, popularity_rank FROM movie_snapshots WHERE snapshot_date = :compare_date
)
SELECT m.title                                    AS "title",
       b.popularity_rank                          AS "rank before",
       n.popularity_rank                          AS "rank now",
       b.popularity_rank - n.popularity_rank      AS "change"
FROM now n
JOIN before b ON b.movie_id = n.movie_id
JOIN movies m ON m.movie_id = n.movie_id
WHERE b.popularity_rank <> n.popularity_rank
ORDER BY ABS(b.popularity_rank - n.popularity_rank) DESC, n.popularity_rank
LIMIT 10;
