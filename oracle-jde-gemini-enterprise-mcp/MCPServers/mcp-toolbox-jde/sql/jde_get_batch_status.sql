-- Tool: jde_get_batch_status
-- Skill: batch_monitor
-- Oracle Bind Variables:
--   :batch_type (string): Batch type code (F0011.ICICUT), e.g. 'G' general accounting, 'V' voucher entry, 'IB' invoices, 'O' PO/contract entries, 'N' inventory. Empty string = any type.
--   :batch_number (string): Batch number (F0011.ICICU), a whole number. Empty string = any.
--   :batch_user (string): JDE user that created the batch (F0011.ICUSER), e.g. 'MS977786'. Empty string = any user.
--   :days_back (string): How many days back to look, by batch date (a whole number). Empty string = 30.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :batch_type AS batch_type,
        :batch_number AS batch_number,
        :batch_user AS batch_user,
        :days_back AS days_back
    FROM dual
)
SELECT
    TO_CHAR(TRIM(b.icicut)) AS batch_type,
    TO_CHAR(TRIM(ty.drdl01)) AS batch_type_description,
    b.icicu AS batch_number,
    TO_CHAR(TRIM(b.icist)) AS status_code,
    NVL(TO_CHAR(TRIM(st.drdl01)), 'Pending') AS status,
    TO_CHAR(TRIM(b.icuser)) AS batch_user,
    CASE WHEN b.icdicj > 0 THEN TO_DATE(TO_CHAR(1900000 + b.icdicj), 'YYYYDDD') END AS batch_date,
    b.icndo AS documents,
    b.icame AS amount_expected_raw,
    TO_CHAR(TRIM(b.icbal)) AS out_of_balance_flag
FROM params p
CROSS JOIN proddta.f0011 b
LEFT JOIN prodctl.f0005 ty ON TRIM(ty.drsy) = '98' AND TRIM(ty.drrt) = 'IT' AND TRIM(ty.drky) = TRIM(b.icicut)
LEFT JOIN prodctl.f0005 st ON TRIM(st.drsy) = '98' AND TRIM(st.drrt) = 'IC' AND TRIM(st.drky) = TRIM(b.icist)
WHERE (p.batch_type IS NULL OR TRIM(b.icicut) = UPPER(TRIM(p.batch_type)))
  AND (p.batch_number IS NULL OR b.icicu = TO_NUMBER(p.batch_number))
  AND (p.batch_user IS NULL OR TRIM(b.icuser) = UPPER(TRIM(p.batch_user)))
  AND b.icdicj >= (TO_NUMBER(TO_CHAR(SYSDATE - NVL(TO_NUMBER(p.days_back), 30), 'YYYY')) - 1900) * 1000
                  + TO_NUMBER(TO_CHAR(SYSDATE - NVL(TO_NUMBER(p.days_back), 30), 'DDD'))
ORDER BY b.icdicj DESC, b.icicu DESC
FETCH FIRST 50 ROWS ONLY;
