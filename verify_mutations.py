"""Run independent mutations against the full test module in temporary copies."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


MUTATIONS = [
    ("UCS 50 to 60", "(50.0, 7, False)", "(60.0, 7, False)"),
    ("Tunnel unfavourable -10 to -1", '"uf": -10', '"uf": -1'),
    ("Foundation fair -7 to 0", '"fair": -7', '"fair": 0'),
    ("Inflow 125 to 1000", "if flow_per_10m_lpm <= 125:", "if flow_per_10m_lpm <= 1000:"),
    ("Class III bolt length", "Systematic bolts 4 m long", "Systematic bolts 8 m long"),
    ("Class V shotcrete removed", '"shotcrete": "150-200 mm in crown, 150 mm in sides, and 50 mm on face."',
     '"shotcrete": ""'),
    ("Class II limit 61 to 70", '"min": 61,', '"min": 70,'),
    ("RQD 90 to 95", "(90.0, 20, False)", "(95.0, 20, False)"),
    ("Class I cohesion", '"cohesion": "> 400 kPa"', '"cohesion": "> 40 kPa"'),
    ("R5 description", "100-250 MPa, many hammer blows", "10-25 MPa, many hammer blows"),
    ("GUI cohesion uses friction", "Cohesion (c)   : {res.cohesion_range} (~{res.cohesion_est_kpa:.0f}",
     "Cohesion (c)   : {res.cohesion_range} (~{res.friction_est_deg:.0f}", True),
    ("GUI Q uses modulus", "{res.q_value:.2f} | GSI:",
     "{res.modulus_gpa:.2f} | GSI:", True),
    ("GUI colour band", '(0, 20, "#dc2626")', '(0, 20, "#000000")', True),
    ("GUI report button", "command=self._show_report", "command=lambda: None", True),
]


def main():
    root = Path(__file__).resolve().parent
    source = (root / "rmr_calculator.py").read_text(encoding="utf-8")
    success = True
    for mutation in MUTATIONS:
        name, old, new, *flags = mutation
        gui = bool(flags and flags[0])
        if source.count(old) != 1:
            print(f"ERROR {name} — expected one mutation target")
            success = False
            continue
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            (work / "rmr_calculator.py").write_text(source.replace(old, new, 1), encoding="utf-8")
            shutil.copyfile(root / "test_rmr_calculator.py", work / "test_rmr_calculator.py")
            result = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "-v", "test_rmr_calculator"],
                cwd=work, text=True, capture_output=True, check=False,
            )
            output = result.stdout + result.stderr
            caught = result.returncode == 1 and "FAIL:" in output and "ERROR:" not in output
            failures = [line for line in output.splitlines() if line.startswith("FAIL:")]
            if gui and not caught and result.returncode == 0 and "skipped" in output:
                print(f"SKIPPED {name} (GUI unavailable)")
                continue
            print(f"{'CAUGHT' if caught else 'MISSED'} {name}")
            if failures:
                print(f"  {failures[0]}")
            if not caught:
                success = False
                print(output)
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
