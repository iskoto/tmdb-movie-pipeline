-- Data quality checks that failed at least once in the 30 days up to the report date.
SELECT check_name                              AS "check",
       severity                                AS "severity",
       SUM(passed = 0)                         AS "failed runs",
       COUNT(*)                                AS "total runs",
       MAX(CASE WHEN passed = 0 THEN observed END) AS "worst value",
       MAX(threshold)                          AS "threshold"
FROM quality_checks
WHERE substr(run_at, 1, 10) BETWEEN date(:report_date, '-30 days') AND :report_date
GROUP BY check_name, severity
HAVING SUM(passed = 0) > 0
ORDER BY severity, "failed runs" DESC;
