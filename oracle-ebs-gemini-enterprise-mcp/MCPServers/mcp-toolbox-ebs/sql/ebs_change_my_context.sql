-- Tool: ebs_change_my_context
-- Skill: context_switching
-- Requires: wrapper
-- Oracle Bind Variables:
--   :operating_unit (string): Operating unit name, from ebs_list_my_operating_units. Empty string = the default operating unit of the responsibility.
--   :responsibility (string): Responsibility name, from ebs_list_my_responsibilities. Empty string = the user's first responsibility.
--   :application_short_name (string): Application short name, from ebs_list_my_responsibilities (e.g. 'INV', 'SQLAP'). Empty string = the application of the responsibility.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :operating_unit AS operating_unit,
        :responsibility AS responsibility,
        :application_short_name AS application_short_name
    FROM dual
)
SELECT apps.xx_ai_security_pkg.set_context(p.operating_unit, p.responsibility, p.application_short_name) AS result
FROM params p;
