"""The two columns a test cycle uses on the Test Cases sheet, shared by
build.py, record_results.py and run_cycle.py.

  Run in this cycle   Y = run it in this cycle, N = not (the default). You set it.
  Status              written by the run:  P passed,  F failed,  C cannot test
                      (Details says why).
"""
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

COLUMN = "Run in this cycle"
RUN_VALUES = ("Y", "N")
STATUS_VALUES = ("P", "F", "C")
MEANING = {"P": "passed", "F": "failed", "C": "cannot test"}

FILLS = {
    "Y": PatternFill("solid", fgColor="BDD7EE"),
    "P": PatternFill("solid", fgColor="C6EFCE"),
    "F": PatternFill("solid", fgColor="FFC7CE"),
    "C": PatternFill("solid", fgColor="FFEB9C"),
}


def add_rules(ws, run_letter: str, status_letter: str, last_row: int) -> None:
    """Drop-down and colour for Run in this cycle (Y/N) and colours for Status."""
    run_rng, status_rng = f"{run_letter}2:{run_letter}{last_row}", f"{status_letter}2:{status_letter}{last_row}"
    ws.conditional_formatting.add(run_rng, CellIsRule(operator="equal", formula=['"Y"'], fill=FILLS["Y"]))
    for value in STATUS_VALUES:
        ws.conditional_formatting.add(status_rng, CellIsRule(operator="equal", formula=[f'"{value}"'], fill=FILLS[value]))
    dv = DataValidation(type="list", formula1='"Y,N"', allow_blank=False, showInputMessage=True,
                        promptTitle=COLUMN, prompt="Y = run this case in this cycle. N = skip it.")
    ws.add_data_validation(dv)
    dv.add(run_rng)


def case_key(feature, test, scenario="") -> str:
    """Stable key for carrying a row's values across a rebuild."""
    return "|".join(" ".join(str(v or "").split()) for v in (feature, test, scenario))
