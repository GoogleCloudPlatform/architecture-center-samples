-- Tool: ebs_create_onhand
-- Skill: transaction_actions
-- Requires: wrapper
-- Oracle Bind Variables:
--   :item (string): Item number (MTL_SYSTEM_ITEMS_B.SEGMENT1).
--   :quantity (float): Quantity to receive into stock.
--   :location (string): Inventory organization code (e.g. 'S1').
--   :sub_inventory (string): Subinventory to receive into. Empty string = 'Stores'.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :item AS item,
        :quantity AS quantity,
        :location AS location,
        :sub_inventory AS sub_inventory
    FROM dual
)
SELECT apps.ge_ebs_mcp_tools.create_onhand(p.item, p.quantity, p.location, NVL(p.sub_inventory, 'Stores')) AS result
FROM params p;
