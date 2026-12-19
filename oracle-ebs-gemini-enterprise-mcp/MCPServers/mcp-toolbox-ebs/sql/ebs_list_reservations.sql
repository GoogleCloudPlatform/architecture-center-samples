-- Tool: ebs_list_reservations
-- Skill: transaction_actions
-- Oracle Bind Variables:
--   :item (string): Item number (MTL_SYSTEM_ITEMS_B.SEGMENT1), exact match. Empty string = any item.
--   :location (string): Inventory organization code (e.g. 'S1'). Empty string = every organization.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :item AS item,
        :location AS location
    FROM dual
)
SELECT
    mr.reservation_id,
    msi.segment1 AS item_number,
    mp.organization_code AS location,
    mr.subinventory_code AS sub_inventory,
    mr.reservation_quantity,
    mr.reservation_uom_code,
    mr.demand_source_name,
    mr.requirement_date,
    mr.creation_date,
    fu.user_name AS created_by
FROM apps.mtl_reservations mr
JOIN apps.mtl_system_items_b msi ON msi.inventory_item_id = mr.inventory_item_id
                                AND msi.organization_id = mr.organization_id
JOIN apps.mtl_parameters mp ON mp.organization_id = mr.organization_id
LEFT JOIN apps.fnd_user fu ON fu.user_id = mr.created_by
CROSS JOIN params p
WHERE (p.item IS NULL OR UPPER(msi.segment1) = UPPER(p.item))
  AND (p.location IS NULL OR mp.organization_code = UPPER(p.location))
ORDER BY mr.creation_date DESC
FETCH FIRST 50 ROWS ONLY;
