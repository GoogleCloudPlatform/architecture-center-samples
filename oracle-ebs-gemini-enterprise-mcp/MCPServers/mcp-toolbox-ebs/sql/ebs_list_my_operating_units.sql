-- Tool: ebs_list_my_operating_units
-- Skill: context_discovery
-- Requires: wrapper
-- -----------------------------------------------------------------------------
SELECT DISTINCT
    hou.name AS operating_unit_name,
    hou.organization_id AS org_id,
    r.responsibility_name,
    fa.application_short_name
FROM apps.fnd_user u
JOIN apps.fnd_user_resp_groups_direct urg ON urg.user_id = u.user_id
JOIN apps.fnd_responsibility_vl r ON r.responsibility_id = urg.responsibility_id
                                 AND r.application_id = urg.responsibility_application_id
JOIN apps.fnd_application_vl fa ON fa.application_id = r.application_id
JOIN apps.fnd_profile_option_values fpov ON fpov.level_value = urg.responsibility_id
                                        AND fpov.level_id = 10003   -- responsibility level
JOIN apps.fnd_profile_options fpo ON fpo.profile_option_id = fpov.profile_option_id
                                 AND fpo.profile_option_name = 'ORG_ID'
JOIN apps.hr_operating_units hou ON fpov.profile_option_value = TO_CHAR(hou.organization_id)
WHERE (u.end_date IS NULL OR u.end_date > SYSDATE)
  AND ((INSTR(SYS_CONTEXT('USERENV', 'CLIENT_IDENTIFIER'), '@') > 0
        AND UPPER(u.email_address) = UPPER(SYS_CONTEXT('USERENV', 'CLIENT_IDENTIFIER')))
    OR (INSTR(SYS_CONTEXT('USERENV', 'CLIENT_IDENTIFIER'), '@') = 0
        AND u.user_name = UPPER(SYS_CONTEXT('USERENV', 'CLIENT_IDENTIFIER'))))
  AND (urg.end_date IS NULL OR urg.end_date > SYSDATE)
  AND (r.end_date IS NULL OR r.end_date > SYSDATE)
ORDER BY hou.name, r.responsibility_name
FETCH FIRST 200 ROWS ONLY;
