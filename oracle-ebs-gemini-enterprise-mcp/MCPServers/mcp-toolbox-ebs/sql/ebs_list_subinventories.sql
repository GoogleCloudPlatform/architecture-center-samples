-- Tool: ebs_list_subinventories
-- Skill: transaction_actions
-- Oracle Bind Variables:
--   :location (string): Inventory organization code (e.g. 'S1'). Empty string = every organization (up to 100 rows).
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT :location AS location FROM dual
)
SELECT
    mp.organization_code AS location,
    si.secondary_inventory_name AS sub_inventory,
    si.description,
    CASE WHEN si.reservable_type = 1 THEN 'Y' ELSE 'N' END AS reservable,
    si.quantity_tracked,
    si.disable_date
FROM apps.mtl_secondary_inventories si
JOIN apps.mtl_parameters mp ON mp.organization_id = si.organization_id
CROSS JOIN params p
WHERE (p.location IS NULL OR mp.organization_code = UPPER(p.location))
  AND (si.disable_date IS NULL OR si.disable_date > SYSDATE)
ORDER BY mp.organization_code, si.secondary_inventory_name
FETCH FIRST 100 ROWS ONLY;
