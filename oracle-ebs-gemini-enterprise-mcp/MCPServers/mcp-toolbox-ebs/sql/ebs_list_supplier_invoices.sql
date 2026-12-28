-- Tool: ebs_list_supplier_invoices
-- Skill: transaction_actions
-- Oracle Bind Variables:
--   :vendor_id (integer): Supplier ID (AP_SUPPLIERS.VENDOR_ID).
--   :invoice_num (string): Invoice number, exact match. Empty string = every invoice of the supplier.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :vendor_id AS vendor_id,
        :invoice_num AS invoice_num
    FROM dual
)
SELECT
    ai.invoice_id,
    ai.invoice_num,
    ai.invoice_date,
    ai.invoice_amount,
    ai.invoice_currency_code,
    ai.payment_status_flag,
    ai.source,
    ai.org_id,
    ai.vendor_site_id,
    ai.creation_date
FROM apps.ap_invoices_all ai
CROSS JOIN params p
WHERE ai.vendor_id = p.vendor_id
  AND (p.invoice_num IS NULL OR ai.invoice_num = p.invoice_num)
ORDER BY ai.creation_date DESC
FETCH FIRST 50 ROWS ONLY;
