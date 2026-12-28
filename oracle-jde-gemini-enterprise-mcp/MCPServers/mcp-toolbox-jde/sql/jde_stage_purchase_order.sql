-- Tool: jde_stage_purchase_order
-- Skill: staging_transactions
-- Requires: wrapper
-- Oracle Bind Variables:
--   :headers (string): JSON array of purchase order header rows for F4301Z1 (Purchase Order Header - Unedited Transaction File), e.g. [{"SYEDTN":"PO-1","SYEDLN":0,"SYEDBT":"B4","SYAN8":4242}]. Keys are column names from jde_describe_staging_table.
--   :details (string): JSON array of purchase order detail rows for F4311Z1 (Purchase Order Detail - Unedited Transaction File), same key rules.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :headers AS headers,
        :details AS details
    FROM dual
)
SELECT jde_ai.xx_ai_staging_pkg.stage_purchase_order(p.headers, p.details) AS result
FROM params p;
