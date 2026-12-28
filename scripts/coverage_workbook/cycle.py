"""The 'Run in this cycle' column of the Test Cases sheet, shared by
build.py (makes the column), record_results.py and run_cycle.py.

Values:
  N  not in this cycle (the default)
  Y  run it in this cycle (you set this)
  P  ran and passed              } written by run_cycle.py
  F  ran and failed              } for every Y row
  C  could not be tested         } (reason in Details)
"""
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

COLUMN = "Run in this cycle"
RESULT_COLUMNS = ("Result", "Run date", "Details")
VALUES = ("N", "Y", "P", "F", "C")
MEANING = {"N": "not selected", "Y": "selected, not run yet", "P": "passed", "F": "failed", "C": "cannot test"}

FILLS = {
    "Y": PatternFill("solid", fgColor="BDD7EE"),
    "P": PatternFill("solid", fgColor="C6EFCE"),
    "F": PatternFill("solid", fgColor="FFC7CE"),
    "C": PatternFill("solid", fgColor="FFEB9C"),
}


def add_rules(ws, letter: str, last_row: int) -> None:
    """Drop-down and colours for the column (call after any reset of the
    sheet's conditional formatting)."""
    rng = f"{letter}2:{letter}{last_row}"
    for value, fill in FILLS.items():
        ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=[f'"{value}"'], fill=fill))
    if not any(COLUMN in str(dv.prompt or "") for dv in ws.data_validations.dataValidation):
        dv = DataValidation(type="list", formula1='"' + ",".join(VALUES) + '"', allow_blank=False,
                            showInputMessage=True, promptTitle=COLUMN,
                            prompt=f"{COLUMN}: Y = run it. After a run: P passed, F failed, C cannot test.")
        ws.add_data_validation(dv)
        dv.add(rng)


def case_key(feature, scenario) -> str:
    """Stable key for carrying a row's values across a rebuild (case ids
    renumber when a case is added to a feature)."""
    return f"{str(feature or '').strip()}|{' '.join(str(scenario or '').split())}"
