-- Share of each overview emotion per genre (genres with at least 5 movies on the report date).
-- A sanity check of the NLP model: Horror should lean towards fear, for example.
SELECT g.name                                                      AS "genre",
       COUNT(*)                                                    AS "movies",
       ROUND(100.0 * SUM(e.emotion = 'fear')     / COUNT(*))       AS "fear %",
       ROUND(100.0 * SUM(e.emotion = 'anger')    / COUNT(*))       AS "anger %",
       ROUND(100.0 * SUM(e.emotion = 'sadness')  / COUNT(*))       AS "sadness %",
       ROUND(100.0 * SUM(e.emotion = 'disgust')  / COUNT(*))       AS "disgust %",
       ROUND(100.0 * SUM(e.emotion = 'joy')      / COUNT(*))       AS "joy %",
       ROUND(100.0 * SUM(e.emotion = 'surprise') / COUNT(*))       AS "surprise %",
       ROUND(100.0 * SUM(e.emotion = 'neutral')  / COUNT(*))       AS "neutral %"
FROM movie_snapshots s
JOIN movie_genres mg   ON mg.movie_id = s.movie_id
JOIN genres g          ON g.genre_id = mg.genre_id
JOIN movie_emotions e  ON e.movie_id = s.movie_id
WHERE s.snapshot_date = :report_date
GROUP BY g.name
HAVING COUNT(*) >= 5
ORDER BY "fear %" DESC, g.name;
