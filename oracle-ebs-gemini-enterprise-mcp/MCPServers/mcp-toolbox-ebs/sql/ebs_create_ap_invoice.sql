-- Tool: ebs_create_ap_invoice
-- Skill: transaction_actions
-- Requires: wrapper
-- Oracle Bind Variables:
--   :vendor_id (integer): Supplier ID (AP_SUPPLIERS.VENDOR_ID), e.g. from ebs_lookup_parties_and_vendors or ebs_create_supplier.
--   :invoice_num (string): Invoice number to enter.
--   :amount (float): Invoice amount (one ITEM line for the full amount).
--   :supplier_site (string): Supplier site code or part of it. Empty string = the supplier's default site (created if missing).
--   :description (string): Line description. Empty string = a default text.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :vendor_id AS vendor_id,
        :invoice_num AS invoice_num,
        :amount AS amount,
        :supplier_site AS supplier_site,
        :description AS description
    FROM dual
)
SELECT apps.ge_ebs_mcp_tools.create_ap_invoice(p.vendor_id, p.invoice_num, p.amount, p.supplier_site, p.description) AS result
FROM params p;
