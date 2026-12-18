-- Tool: ebs_get_onhand
-- Skill: transaction_actions
-- Oracle Bind Variables:
--   :item (string): Item number (MTL_SYSTEM_ITEMS_B.SEGMENT1), exact match.
--   :location (string): Inventory organization code (e.g. 'S1'). Empty string = every organization.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :item AS item,
        :location AS location
    FROM dual
),
oh AS (
    SELECT inventory_item_id, organization_id, subinventory_code,
           SUM(primary_transaction_quantity) AS onhand_qty
    FROM apps.mtl_onhand_quantities_detail
    GROUP BY inventory_item_id, organization_id, subinventory_code
),
rs AS (
    SELECT inventory_item_id, organization_id, subinventory_code,
           SUM(primary_reservation_quantity) AS reserved_qty
    FROM apps.mtl_reservations
    GROUP BY inventory_item_id, organization_id, subinventory_code
)
SELECT
    msi.segment1 AS item_number,
    mp.organization_code AS location,
    oh.subinventory_code AS sub_inventory,
    msi.primary_uom_code,
    oh.onhand_qty,
    NVL(rs.reserved_qty, 0) AS reserved_qty,
    oh.onhand_qty - NVL(rs.reserved_qty, 0) AS available_qty
FROM params p
JOIN apps.mtl_system_items_b msi ON UPPER(msi.segment1) = UPPER(p.item)
JOIN apps.mtl_parameters mp ON mp.organization_id = msi.organization_id
JOIN oh ON oh.inventory_item_id = msi.inventory_item_id AND oh.organization_id = msi.organization_id
LEFT JOIN rs ON rs.inventory_item_id = oh.inventory_item_id
            AND rs.organization_id = oh.organization_id
            AND rs.subinventory_code = oh.subinventory_code
WHERE p.location IS NULL OR mp.organization_code = UPPER(p.location)
ORDER BY mp.organization_code, oh.subinventory_code
FETCH FIRST 100 ROWS ONLY;
