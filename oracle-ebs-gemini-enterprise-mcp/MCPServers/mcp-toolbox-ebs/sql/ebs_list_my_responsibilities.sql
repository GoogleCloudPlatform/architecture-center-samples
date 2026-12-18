-- Tool: ebs_list_my_responsibilities
-- Skill: context_discovery
-- Requires: wrapper
-- -----------------------------------------------------------------------------
SELECT
    r.responsibility_name,
    fa.application_short_name,
    fa.application_name,
    urg.start_date,
    urg.end_date
FROM apps.fnd_user u
JOIN apps.fnd_user_resp_groups_direct urg ON urg.user_id = u.user_id
JOIN apps.fnd_responsibility_vl r ON r.responsibility_id = urg.responsibility_id
                                 AND r.application_id = urg.responsibility_application_id
JOIN apps.fnd_application_vl fa ON fa.application_id = r.application_id
WHERE (u.end_date IS NULL OR u.end_date > SYSDATE)
  AND ((INSTR(SYS_CONTEXT('USERENV', 'CLIENT_IDENTIFIER'), '@') > 0
        AND UPPER(u.email_address) = UPPER(SYS_CONTEXT('USERENV', 'CLIENT_IDENTIFIER')))
    OR (INSTR(SYS_CONTEXT('USERENV', 'CLIENT_IDENTIFIER'), '@') = 0
        AND u.user_name = UPPER(SYS_CONTEXT('USERENV', 'CLIENT_IDENTIFIER'))))
  AND (urg.end_date IS NULL OR urg.end_date > SYSDATE)
  AND (r.end_date IS NULL OR r.end_date > SYSDATE)
ORDER BY r.responsibility_name
FETCH FIRST 200 ROWS ONLY;
