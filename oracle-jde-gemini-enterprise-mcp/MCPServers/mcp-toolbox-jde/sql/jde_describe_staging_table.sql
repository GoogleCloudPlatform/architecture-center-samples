-- Tool: jde_describe_staging_table
-- Skill: staging_transactions
-- Oracle Bind Variables:
--   :record (string): Batch interface table: F0911Z1, F0411Z1, F4201Z1, F4211Z1, F4301Z1, F4311Z1 or F0101Z2. Empty string = all of them (a long list).
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT :record AS record FROM dual
)
SELECT
    atc.table_name AS record,
    atc.column_id,
    atc.column_name,
    atc.data_type,
    atc.char_length AS length,
    atc.data_precision,
    atc.data_scale,
    CASE WHEN atc.nullable = 'N' THEN 'Y' ELSE 'N' END AS required
FROM all_tab_columns atc
CROSS JOIN params p
WHERE atc.owner = UPPER('proddta')
  AND atc.table_name IN ('F0911Z1', 'F0411Z1', 'F4201Z1', 'F4211Z1', 'F4301Z1', 'F4311Z1', 'F0101Z2')
  AND (p.record IS NULL OR atc.table_name = UPPER(TRIM(p.record)))
ORDER BY atc.table_name, atc.column_id
FETCH FIRST 400 ROWS ONLY;
