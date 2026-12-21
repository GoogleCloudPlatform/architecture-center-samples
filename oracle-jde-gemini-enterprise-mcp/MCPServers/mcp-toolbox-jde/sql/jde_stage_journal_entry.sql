-- Tool: jde_stage_journal_entry
-- Skill: staging_transactions
-- Requires: wrapper
-- Oracle Bind Variables:
--   :lines (string): JSON array of journal entry line rows for F0911Z1, e.g. [{"VNEDTN":"JE-1","VNEDLN":1,"VNEDBT":"B1","VNDCT":"JE","VNAA":12550}]. Keys are column names from jde_describe_staging_table.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT :lines AS lines FROM dual
)
SELECT jde_ai.xx_ai_staging_pkg.stage_journal_entry(p.lines) AS result
FROM params p;
