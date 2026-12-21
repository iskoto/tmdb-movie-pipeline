-- Size and time span of the collected data.
SELECT COUNT(DISTINCT snapshot_date)              AS "days tracked",
       MIN(snapshot_date)                         AS "first day",
       MAX(snapshot_date)                         AS "latest day",
       (SELECT COUNT(*) FROM movies)              AS "distinct movies seen",
       (SELECT COUNT(*) FROM movie_emotions)      AS "overviews scored"
FROM movie_snapshots;
