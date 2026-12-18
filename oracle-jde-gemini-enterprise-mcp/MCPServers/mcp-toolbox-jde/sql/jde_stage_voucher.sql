-- Tool: jde_stage_voucher
-- Skill: staging_transactions
-- Requires: wrapper
-- Oracle Bind Variables:
--   :headers (string): JSON array of voucher header rows for F0411Z1 (Voucher Transactions - Batch Upload), e.g. [{"VLEDTN":"V-1","VLEDLN":1,"VLEDBT":"B2","VLVR01":"INV-100","VLAG":12550}]. Keys are column names from jde_describe_staging_table.
--   :gl_lines (string): JSON array of the voucher's G/L distribution rows for F0911Z1, same key rules.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :headers AS headers,
        :gl_lines AS gl_lines
    FROM dual
)
SELECT jde_ai.xx_ai_staging_pkg.stage_voucher(p.headers, p.gl_lines) AS result
FROM params p;
