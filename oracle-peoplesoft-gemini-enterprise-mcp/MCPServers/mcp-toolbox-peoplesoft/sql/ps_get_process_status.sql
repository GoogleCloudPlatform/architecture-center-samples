-- Tool: ps_get_process_status
-- Skill: process_monitor
-- Oracle Bind Variables:
--   :process_name (string): Part of the process name (e.g. 'VCHRBLD', 'PO_REQLOAD', 'FS_JGEN', 'TL_TIMEADMIN'). Empty string = any process.
--   :run_status (string): Run status code (e.g. '9') or text (e.g. 'Success', 'Error', 'Queued', 'Processing'). Empty string = any status.
--   :oprid (string): Operator ID that requested the run (e.g. 'PS'). Empty string = any operator.
--   :days_back (string): How many days back to look, by request time (a whole number). Empty string = 7.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :process_name AS process_name,
        :run_status AS run_status,
        :oprid AS oprid,
        :days_back AS days_back
    FROM dual
),
status_text AS (
    SELECT fieldvalue, xlatlongname
    FROM (
        SELECT x.fieldvalue, x.xlatlongname,
               ROW_NUMBER() OVER (PARTITION BY x.fieldvalue ORDER BY x.effdt DESC) AS rn
        FROM sysadm.psxlatitem x
        WHERE x.fieldname = 'RUNSTATUS' AND x.eff_status = 'A' AND x.effdt <= SYSDATE
    )
    WHERE rn = 1
)
SELECT
    r.prcsinstance AS process_instance,
    r.prcstype AS process_type,
    r.prcsname AS process_name,
    d.descr AS process_description,
    r.oprid,
    r.runcntlid AS run_control_id,
    r.runstatus AS run_status,
    st.xlatlongname AS run_status_text,
    r.rqstdttm AS requested_at,
    r.begindttm AS started_at,
    r.enddttm AS ended_at,
    r.prcsrtncd AS return_code
FROM params p
CROSS JOIN sysadm.psprcsrqst r
LEFT JOIN sysadm.ps_prcsdefn d ON d.prcstype = r.prcstype AND d.prcsname = r.prcsname
LEFT JOIN status_text st ON st.fieldvalue = r.runstatus
WHERE r.rqstdttm >= SYSDATE - NVL(TO_NUMBER(p.days_back), 7)
  AND (p.process_name IS NULL OR UPPER(r.prcsname) LIKE UPPER('%' || p.process_name || '%'))
  AND (p.oprid IS NULL OR r.oprid = UPPER(p.oprid))
  AND (p.run_status IS NULL OR r.runstatus = p.run_status OR UPPER(st.xlatlongname) = UPPER(p.run_status))
ORDER BY r.prcsinstance DESC
FETCH FIRST 50 ROWS ONLY;
