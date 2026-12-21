-- Tool: jde_stage_sales_order
-- Skill: staging_transactions
-- Requires: wrapper
-- Oracle Bind Variables:
--   :headers (string): JSON array of sales order header rows for F4201Z1 (Sales Order Header - Unedited Transaction File), e.g. [{"SYEDTN":"SO-1","SYEDLN":0,"SYEDBT":"B3","SYAN8":4242}]. Keys are column names from jde_describe_staging_table.
--   :details (string): JSON array of sales order detail rows for F4211Z1 (Sales Order Detail - Unedited Transaction File), same key rules.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :headers AS headers,
        :details AS details
    FROM dual
)
SELECT jde_ai.xx_ai_staging_pkg.stage_sales_order(p.headers, p.details) AS result
FROM params p;
