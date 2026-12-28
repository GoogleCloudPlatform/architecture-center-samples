-- Tool: ebs_reserve_item
-- Skill: transaction_actions
-- Requires: wrapper
-- Oracle Bind Variables:
--   :item (string): Item number (MTL_SYSTEM_ITEMS_B.SEGMENT1) to reserve; a reservable item in the user's operating unit.
--   :quantity (float): Quantity to reserve, in the item's primary unit of measure (Ea).
--   :location (string): Inventory organization code (e.g. 'S1'). Empty string = any organization of the user's operating unit.
--   :sub_inventory (string): Subinventory to reserve from. Empty string = 'Stores'.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :item AS item,
        :quantity AS quantity,
        :location AS location,
        :sub_inventory AS sub_inventory
    FROM dual
)
SELECT apps.ge_ebs_mcp_tools.reserve_item(p.item, p.quantity, p.location, NVL(p.sub_inventory, 'Stores')) AS result
FROM params p;
