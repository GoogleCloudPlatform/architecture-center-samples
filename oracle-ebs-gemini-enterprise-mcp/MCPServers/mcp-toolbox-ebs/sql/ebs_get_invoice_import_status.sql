-- Tool: ebs_get_invoice_import_status
-- Skill: transaction_actions
-- Oracle Bind Variables:
--   :vendor_id (integer): Supplier ID (AP_SUPPLIERS.VENDOR_ID).
--   :invoice_num (string): Invoice number, exact match. Empty string = the supplier's latest interface rows.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :vendor_id AS vendor_id,
        :invoice_num AS invoice_num
    FROM dual
)
SELECT
    aii.invoice_id,
    aii.invoice_num,
    aii.status AS interface_status,
    aii.request_id,
    aii.group_id,
    air.reject_lookup_code,
    aii.creation_date
FROM apps.ap_invoices_interface aii
LEFT JOIN apps.ap_interface_rejections air
       ON air.parent_table = 'AP_INVOICES_INTERFACE' AND air.parent_id = aii.invoice_id
CROSS JOIN params p
WHERE aii.vendor_id = p.vendor_id
  AND (p.invoice_num IS NULL OR aii.invoice_num = p.invoice_num)
ORDER BY aii.creation_date DESC, aii.invoice_id
FETCH FIRST 50 ROWS ONLY;
