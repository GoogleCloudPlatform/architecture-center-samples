-- Tool: ebs_create_expense_report
-- Skill: transaction_actions
-- Requires: wrapper
-- Oracle Bind Variables:
--   :report_number (string): Unique expense report / invoice number (e.g. 'EXP-ATL-9921-V3').
--   :purpose_description (string): Claimant name, federal grant or cost center, and business purpose of the trip.
--   :week_end_date (string): Report week-ending date, YYYY-MM-DD. Empty string = today.
--   :expense_lines_json (string): JSON array of expense lines. Each object needs 'amount' (number) and 'description' (string); optional 'category' (ACCOMMODATIONS, AIRFARE, MEALS, PARKING), 'justification', 'start_date' and 'end_date' (YYYY-MM-DD).
--   :receipt_ocr_text (string): OCR transcript or structured summary of the uploaded receipt, attached to the report header. Empty string = no attachment.
--   :employee_id (string): Employee PERSON_ID (PER_ALL_PEOPLE_F.PERSON_ID) the report is for. Empty string = the package default.
-- -----------------------------------------------------------------------------
WITH params AS (
    SELECT
        :report_number AS report_number,
        :purpose_description AS purpose_description,
        :week_end_date AS week_end_date,
        :expense_lines_json AS expense_lines_json,
        :receipt_ocr_text AS receipt_ocr_text,
        :employee_id AS employee_id
    FROM dual
)
SELECT apps.ge_ebs_mcp_tools.create_expense_report(
    p_report_number       => p.report_number,
    p_purpose_description => p.purpose_description,
    p_week_end_date       => p.week_end_date,
    p_expense_lines_json  => p.expense_lines_json,
    p_receipt_ocr_text    => p.receipt_ocr_text,
    p_employee_id         => TO_NUMBER(p.employee_id)
) AS result
FROM params p;
