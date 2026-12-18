-- Tool: ebs_find_items
-- Skill: transaction_actions
-- Oracle Bind Variables:
--   :keyword (string): Part of the item number or description (e.g. 'O-ring'). Empty string = any.
--   :location (string): Inventory organization code (e.g. 'S1'). Empty string = every organization.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :keyword AS keyword,
        :location AS location
    FROM dual
)
SELECT
    msi.segment1 AS item_number,
    msi.description,
    mp.organization_code AS location,
    msi.organization_id,
    msi.primary_uom_code,
    CASE WHEN msi.reservable_type = 1 THEN 'Y' ELSE 'N' END AS reservable,
    msi.inventory_item_status_code AS item_status,
    msi.inventory_item_id
FROM apps.mtl_system_items_b msi
JOIN apps.mtl_parameters mp ON mp.organization_id = msi.organization_id
CROSS JOIN params p
WHERE (p.keyword IS NULL
       OR UPPER(msi.segment1) LIKE UPPER('%' || p.keyword || '%')
       OR UPPER(msi.description) LIKE UPPER('%' || p.keyword || '%'))
  AND (p.location IS NULL OR mp.organization_code = UPPER(p.location))
  AND msi.enabled_flag = 'Y'
ORDER BY msi.segment1, mp.organization_code
FETCH FIRST 50 ROWS ONLY;
