-- Tool: ebs_list_supplier_sites
-- Skill: transaction_actions
-- Oracle Bind Variables:
--   :vendor_id (integer): Supplier ID (AP_SUPPLIERS.VENDOR_ID), e.g. from ebs_lookup_parties_and_vendors or ebs_create_supplier.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT :vendor_id AS vendor_id FROM dual
)
SELECT
    ss.vendor_site_id,
    ss.vendor_site_code,
    ss.org_id,
    hou.name AS operating_unit_name,
    ss.purchasing_site_flag,
    ss.pay_site_flag,
    ss.primary_pay_site_flag,
    ss.city,
    ss.country,
    ss.inactive_date
FROM apps.ap_supplier_sites_all ss
LEFT JOIN apps.hr_operating_units hou ON hou.organization_id = ss.org_id
CROSS JOIN params p
WHERE ss.vendor_id = p.vendor_id
ORDER BY ss.org_id, ss.vendor_site_code
FETCH FIRST 100 ROWS ONLY;
