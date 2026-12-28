-- Tool: ebs_create_supplier
-- Skill: transaction_actions
-- Requires: wrapper
-- Oracle Bind Variables:
--   :vendor_name (string): Name of the new supplier.
--   :tax_reg_num (string): Tax reference (AP_SUPPLIERS.VAT_REGISTRATION_NUM / tax reference). Empty string = none.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :vendor_name AS vendor_name,
        :tax_reg_num AS tax_reg_num
    FROM dual
)
SELECT apps.ge_ebs_mcp_tools.create_supplier(p.vendor_name, NULL, p.tax_reg_num) AS result
FROM params p;
