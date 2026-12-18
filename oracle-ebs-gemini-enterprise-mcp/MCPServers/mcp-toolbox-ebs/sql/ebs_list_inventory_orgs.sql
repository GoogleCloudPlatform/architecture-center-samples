-- Tool: ebs_list_inventory_orgs
-- Skill: transaction_actions
-- Oracle Bind Variables:
--   :org_id (string): Operating unit ID (HR_OPERATING_UNITS.ORGANIZATION_ID); returns only inventory organizations of that operating unit. Empty string = any.
--   :name_pattern (string): Part of the organization name or code (e.g. 'Seattle' or 'S1'). Empty string = any.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :org_id AS org_id,
        :name_pattern AS name_pattern
    FROM dual
)
SELECT
    mp.organization_code AS location,
    ood.organization_name,
    ood.organization_id,
    ood.operating_unit AS org_id,
    hou.name AS operating_unit_name
FROM apps.mtl_parameters mp
JOIN apps.org_organization_definitions ood ON ood.organization_id = mp.organization_id
LEFT JOIN apps.hr_operating_units hou ON hou.organization_id = ood.operating_unit
CROSS JOIN params p
WHERE (p.org_id IS NULL OR ood.operating_unit = TO_NUMBER(p.org_id))
  AND (p.name_pattern IS NULL
       OR UPPER(ood.organization_name) LIKE UPPER('%' || p.name_pattern || '%')
       OR UPPER(mp.organization_code) LIKE UPPER('%' || p.name_pattern || '%'))
ORDER BY mp.organization_code
FETCH FIRST 100 ROWS ONLY;
