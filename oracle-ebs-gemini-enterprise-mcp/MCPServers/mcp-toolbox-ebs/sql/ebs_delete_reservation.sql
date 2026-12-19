-- Tool: ebs_delete_reservation
-- Skill: transaction_actions
-- Requires: wrapper
-- Oracle Bind Variables:
--   :reservation_id (integer): Reservation ID (MTL_RESERVATIONS.RESERVATION_ID), as returned by ebs_reserve_item.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT :reservation_id AS reservation_id FROM dual
)
SELECT apps.ge_ebs_mcp_tools.delete_reservation(p.reservation_id) AS result
FROM params p;
