-- Movies in the list on the report date that were not in it on the comparison date.
SELECT s.popularity_rank             AS "rank",
       m.title                       AS "title",
       m.release_date                AS "release date"
FROM movie_snapshots s
JOIN movies m ON m.movie_id = s.movie_id
WHERE s.snapshot_date = :report_date
  AND s.movie_id NOT IN (SELECT movie_id FROM movie_snapshots
                         WHERE snapshot_date = :compare_date)
ORDER BY s.popularity_rank
LIMIT 10;
