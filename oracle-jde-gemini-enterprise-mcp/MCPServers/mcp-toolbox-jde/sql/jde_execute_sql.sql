-- Tool: jde_execute_sql
-- Skill: execute_sql
-- Requires: wrapper
-- Oracle Bind Variables:
--   :sql (string): A single SELECT (or WITH) statement to run. No trailing ';'.
-- -----------------------------------------------------------------------------
RTRIM(:sql, ';' || CHR(9) || CHR(10) || CHR(13) || ' ')
