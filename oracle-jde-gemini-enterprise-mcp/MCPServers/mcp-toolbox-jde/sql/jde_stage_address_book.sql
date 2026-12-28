-- Tool: jde_stage_address_book
-- Skill: staging_transactions
-- Requires: wrapper
-- Oracle Bind Variables:
--   :rows (string): JSON array of address book rows for F0101Z2 (Address Book - Unedited Transaction File), e.g. [{"SZEDTN":"AB-1","SZEDLN":1,"SZEDBT":"B5","SZALPH":"Test Customer"}]. Keys are column names from jde_describe_staging_table.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT :rows AS rows FROM dual
)
SELECT jde_ai.xx_ai_staging_pkg.stage_address_book(p.rows) AS result
FROM params p;
