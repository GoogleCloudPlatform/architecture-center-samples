-- Tool: jde_list_staged_transactions
-- Skill: batch_monitor
-- Oracle Bind Variables:
--   :record (string): Batch interface table: F0911Z1 (journal entries), F0411Z1 (vouchers), F4201Z1 / F4211Z1 (sales order header / detail), F4301Z1 / F4311Z1 (purchase order header / detail) or F0101Z2 (address book).
--   :edi_user (string): EDI user ID of the rows (the JDE user that staged them). Empty string = any user.
--   :batch_number (string): EDI batch number (a text, e.g. 'B1'). Empty string = any batch.
--   :processed (string): 'Y' = only rows the batch processor has processed, 'N' = only rows still waiting. Empty string = both.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :record AS record,
        :edi_user AS edi_user,
        :batch_number AS batch_number,
        :processed AS processed
    FROM dual
),
staged AS (
    SELECT 'F0911Z1' AS record, TO_CHAR(TRIM(z.vnedus)) AS edi_user, TO_CHAR(TRIM(z.vnedbt)) AS batch_number, TO_CHAR(TRIM(z.vnedtn)) AS transaction_number,
           z.vnedln AS line_number, TO_CHAR(TRIM(z.vnedsp)) AS processed_flag, TO_CHAR(TRIM(z.vneder)) AS error_flag
    FROM proddta.f0911z1 z
    UNION ALL
    SELECT 'F0411Z1', TO_CHAR(TRIM(z.vledus)), TO_CHAR(TRIM(z.vledbt)), TO_CHAR(TRIM(z.vledtn)), z.vledln, TO_CHAR(TRIM(z.vledsp)), TO_CHAR(TRIM(z.vleder))
    FROM proddta.f0411z1 z
    UNION ALL
    SELECT 'F4201Z1', TO_CHAR(TRIM(z.syedus)), TO_CHAR(TRIM(z.syedbt)), TO_CHAR(TRIM(z.syedtn)), z.syedln, TO_CHAR(TRIM(z.syedsp)), NULL
    FROM proddta.f4201z1 z
    UNION ALL
    SELECT 'F4211Z1', TO_CHAR(TRIM(z.szedus)), TO_CHAR(TRIM(z.szedbt)), TO_CHAR(TRIM(z.szedtn)), z.szedln, TO_CHAR(TRIM(z.szedsp)), NULL
    FROM proddta.f4211z1 z
    UNION ALL
    SELECT 'F4301Z1', TO_CHAR(TRIM(z.syedus)), TO_CHAR(TRIM(z.syedbt)), TO_CHAR(TRIM(z.syedtn)), z.syedln, TO_CHAR(TRIM(z.syedsp)), NULL
    FROM proddta.f4301z1 z
    UNION ALL
    SELECT 'F4311Z1', TO_CHAR(TRIM(z.szedus)), TO_CHAR(TRIM(z.szedbt)), TO_CHAR(TRIM(z.szedtn)), z.szedln, TO_CHAR(TRIM(z.szedsp)), NULL
    FROM proddta.f4311z1 z
    UNION ALL
    SELECT 'F0101Z2', TO_CHAR(TRIM(z.szedus)), TO_CHAR(TRIM(z.szedbt)), TO_CHAR(TRIM(z.szedtn)), z.szedln, TO_CHAR(TRIM(z.szedsp)), NULL
    FROM proddta.f0101z2 z
)
SELECT
    s.record,
    s.edi_user,
    s.batch_number,
    s.transaction_number,
    s.line_number,
    CASE WHEN s.processed_flag = 'Y' THEN 'Y' ELSE 'N' END AS processed,
    s.processed_flag,
    s.error_flag
FROM staged s
CROSS JOIN params p
WHERE s.record = UPPER(TRIM(p.record))
  AND (p.edi_user IS NULL OR s.edi_user = UPPER(TRIM(p.edi_user)))
  AND (p.batch_number IS NULL OR s.batch_number = TRIM(p.batch_number))
  AND (p.processed IS NULL OR (UPPER(p.processed) = 'Y' AND s.processed_flag = 'Y') OR (UPPER(p.processed) = 'N' AND NVL(s.processed_flag, 'N') <> 'Y'))
ORDER BY s.batch_number, s.transaction_number, s.line_number
FETCH FIRST 100 ROWS ONLY;
