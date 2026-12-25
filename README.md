# GeoRMR

GeoRMR is a Rock Mass Rating calculator based on Bieniawski's 1989 Geomechanics Classification (RMR89), written in Python with a desktop GUI and a terminal interface.

## Description

The calculator rates a rock mass from five parameters and an orientation adjustment:

| Code | Parameter | Maximum rating | Input methods |
|---|---|---|---|
| A1 | Intact rock strength | 15 | Direct UCS, core load, point load test, ISRM field grade |
| A2 | Rock quality designation (RQD) | 20 | Direct value, core run, volumetric joint count |
| A3 | Discontinuity spacing | 20 | Direct value, scanline |
| A4 | Discontinuity condition | 30 | Persistence, aperture, roughness, infilling, weathering |
| A5 | Groundwater | 15 | General condition, measured inflow |
| B | Orientation adjustment | 0 to -60 | Tunnel, foundation or slope |

It reports:

- Basic RMR, adjusted RMR89 and rock mass class (I to V)
- Estimates of cohesion, friction angle, Q-value, GSI and deformation modulus
- An approximate MRMR-style adjustment
- Support guidance for tunnels
- A full report with a record of the inputs

Ratings can use the discrete tables or continuous interpolation.

### Limitations

- This is for preliminary assessment and study. It is **not a mine support design**.
- Support guidance applies only to a 10 m span horseshoe tunnel, drill and blast, with vertical stress below 25 MPa.
- The "MRMR-style adjustment" is an approximation. True Laubscher MRMR uses its own rating system.
- Q-value, GSI, cohesion, friction angle and modulus are empirical estimates, not measurements.
- The modulus estimate changes formula above a basic RMR of 50 and drops sharply there (10 GPa at 50, 2 GPa at 51). Treat values near this point with caution.
- Slopes need a separate check of failure mechanisms, for example with Slope Mass Rating (SMR).

## Installation

**Requirements:** Python 3.9 or newer. No third-party packages are needed. The GUI uses Tkinter.

1. Download or copy the project folder to your computer.
2. Open a terminal in that folder.
3. Check your Python version:

   ```bash
   python --version
   ```

4. Check that Tkinter is available (needed only for the GUI):

   ```bash
   python -m tkinter
   ```

   A small test window should open. On Ubuntu or Debian, install it with `sudo apt install python3-tk` if it is missing.

On some systems the command is `python3` instead of `python`.

## Usage

### Desktop GUI

```bash
python rmr_calculator.py
```

Enter your values on the left and the results update live on the right. The **Granite**, **Coal**, **Fault** and **Slope** buttons load example cases. **Show full input report** opens the complete report.

### Interactive terminal

```bash
python rmr_calculator.py --cli
```

Answer each question in turn. Press Enter to accept the starred menu option, or type `back` to revise the previous answer.

### Presets

```bash
python rmr_calculator.py --preset coal
```

| Preset | Case | RMR89 | Class |
|---|---|---|---|
| `granite` | Hard granite drift | 89 | I, Very Good |
| `coal` | Bedded coal roof | 46 | III, Fair |
| `fault` | Shear or fault zone | 5 | V, Very Poor |
| `slope` | Open-pit bench slope | 30 | IV, Poor |

### Use from Python

```python
from rmr_calculator import RmrInputs, calculate_rmr, format_report

inputs = RmrInputs(ucs_mpa=120, rqd_pct=80, spacing_m=0.8, favourability="uf")
result = calculate_rmr(inputs)

print(result.rmr89, result.rock_class)  # 66.0 Class II
print(format_report(inputs, result))
```

Values you leave out use the defaults in `RmrInputs`.

### Tests

```bash
python -m unittest -v test_rmr_calculator
python verify_mutations.py
```

The first command runs the test suite. The second makes deliberate errors in temporary copies of the code and checks that the tests catch them. GUI tests are skipped when Tkinter or a display is unavailable.

## Project Files

| File | Purpose |
|---|---|
| `rmr_calculator.py` | Calculations, GUI and terminal interface |
| `test_rmr_calculator.py` | Test suite |
| `verify_mutations.py` | Checks that the tests detect errors |

## References

- Bieniawski, Z. T. (1989). *Engineering Rock Mass Classifications*. John Wiley & Sons.
- Hoek, E. and Brown, E. T. (1997). Practical estimates of rock mass strength.