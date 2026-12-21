-- The 10 most popular movies on the report date, with rating, emotion and genres.
SELECT s.popularity_rank                 AS "rank",
       m.title                           AS "title",
       substr(m.release_date, 1, 4)      AS "year",
       s.vote_average                    AS "rating",
       s.vote_count                      AS "votes",
       e.emotion                         AS "overview emotion",
       (SELECT GROUP_CONCAT(g.name, ', ')
        FROM movie_genres mg
        JOIN genres g ON g.genre_id = mg.genre_id
        WHERE mg.movie_id = m.movie_id)  AS "genres"
FROM movie_snapshots s
JOIN movies m              ON m.movie_id = s.movie_id
LEFT JOIN movie_emotions e ON e.movie_id = s.movie_id
WHERE s.snapshot_date = :report_date
ORDER BY s.popularity_rank
LIMIT 10;
