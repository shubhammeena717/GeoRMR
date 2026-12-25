"""Mining Rock Mass Rating (RMR89) calculator in pure Python.

Implements Bieniawski (1989) Geomechanics Classification (RMR89) with simple
field/lab sub-calculators (UCS from load/diameter or Point Load Test, RQD from
core run or volumetric joint count Jv, discontinuity spacing from scanline,
groundwater per 10 m, strike & dip orientation), MRMR-style adjustment (approximate),
empirical rock mass correlations, and civil tunnel support guidance for preliminary
assessment under the stated reference conditions. This is not a mine support design.

References include Z. T. Bieniawski, Engineering Rock Mass Classifications
(John Wiley & Sons, 1989), and E. Hoek and E. T. Brown, Practical estimates
of rock mass strength (1997). See README.md for the source links and limitations.

Usage:
    python rmr_calculator.py               # Launch Tkinter desktop GUI
    python rmr_calculator.py --cli         # Interactive terminal calculator
    python rmr_calculator.py --preset coal # Print report for a mining preset
"""

from __future__ import annotations

import argparse
import math
import sys
from contextlib import redirect_stdout
from dataclasses import dataclass, replace
from typing import Dict, List, Sequence, Tuple

ADJUSTMENT_LABEL = "MRMR-style adjustment (approximate)"
ADJUSTMENT_NOTE = "True Laubscher MRMR uses Laubscher's own rating system."
FACTOR_BOUNDS = {
    "mrmr_blast": (0.80, 1.00),
    "mrmr_stress": (0.65, 1.10),
    "mrmr_weather": (0.50, 1.00),
    "mrmr_orient": (0.70, 1.00),
}


ORIENTATION_PENALTIES: Dict[str, Dict[str, int]] = {
    "tunnel": {"vf": 0, "f": -2, "fair": -5, "uf": -10, "vuf": -12},
    "foundation": {"vf": 0, "f": -2, "fair": -7, "uf": -15, "vuf": -25},
    "slope": {"vf": 0, "f": -5, "fair": -25, "uf": -50, "vuf": -60},
}

FAVOURABILITY_LABELS: Dict[str, str] = {
    "vf": "Very Favourable",
    "f": "Favourable",
    "fair": "Fair",
    "uf": "Unfavourable",
    "vuf": "Very Unfavourable",
}
STRIKE_LABELS = {
    "perp_with": "Perpendicular, drive with dip",
    "perp_against": "Perpendicular, drive against dip",
    "parallel": "Parallel to tunnel axis",
}

ISRM_FIELD_GRADES: Dict[str, Tuple[str, float]] = {
    "R6": ("Extremely strong (>250 MPa, chipped only by hammer)", 275.0),
    "R5": ("Very strong (100-250 MPa, many hammer blows)", 175.0),
    "R4": ("Strong (50-100 MPa, >1 hammer blow)", 75.0),
    "R3": ("Medium strong (25-50 MPa, 1 firm blow)", 37.0),
    "R2": ("Weak (5-25 MPa, peeled by knife with difficulty)", 15.0),
    "R1": ("Very weak (1-5 MPa, easily peeled by knife)", 3.0),
    "R0": ("Extremely weak (<1 MPa, indented by thumbnail)", 0.5),
}

DISCONTINUITY_SUBTABLES: Dict[str, List[Tuple[str, int]]] = {
    "persistence": [
        ("< 1 m", 6),
        ("1 - 3 m", 4),
        ("3 - 10 m", 2),
        ("10 - 20 m", 1),
        ("> 20 m", 0),
    ],
    "aperture": [
        ("None / tight", 6),
        ("< 0.1 mm", 5),
        ("0.1 - 1.0 mm", 4),
        ("1 - 5 mm", 1),
        ("> 5 mm", 0),
    ],
    "roughness": [
        ("Very rough", 6),
        ("Rough", 5),
        ("Slightly rough", 3),
        ("Smooth", 1),
        ("Slickensided", 0),
    ],
    "infilling": [
        ("None", 6),
        ("Hard filling < 5 mm", 4),
        ("Hard filling > 5 mm", 2),
        ("Soft filling < 5 mm", 2),
        ("Soft filling > 5 mm", 0),
    ],
    "weathering": [
        ("Unweathered / fresh", 6),
        ("Slightly weathered", 5),
        ("Moderately weathered", 3),
        ("Highly weathered", 1),
        ("Decomposed", 0),
    ],
}

GROUNDWATER_STATES: List[Tuple[str, int]] = [
    ("Completely dry (0 L/min per 10 m)", 15),
    ("Damp (< 10 L/min per 10 m)", 10),
    ("Wet (10 - 25 L/min per 10 m)", 7),
    ("Dripping (25 - 125 L/min per 10 m)", 4),
    ("Flowing (> 125 L/min per 10 m)", 0),
]

ROCK_CLASSES: List[dict] = [
    {
        "min": 81,
        "num": "Class I",
        "desc": "Very Good Rock",
        "cohesion": "> 400 kPa",
        "friction": "> 45 deg",
        "standup": "20 years for 15 m span",
        "excav": "Full face; 3 m advance.",
        "bolts": "Generally no support required except occasional spot bolting.",
        "shotcrete": "None.",
        "sets": "None.",
    },
    {
        "min": 61,
        "num": "Class II",
        "desc": "Good Rock",
        "cohesion": "300-400 kPa",
        "friction": "35-45 deg",
        "standup": "1 year for 10 m span",
        "excav": "Full face, 1.0-1.5 m advance. Complete support 20 m from face.",
        "bolts": "Locally, bolts in crown 3 m long, spaced 2.5 m with occasional wire mesh.",
        "shotcrete": "50 mm in crown where required.",
        "sets": "None.",
    },
    {
        "min": 41,
        "num": "Class III",
        "desc": "Fair Rock",
        "cohesion": "200-300 kPa",
        "friction": "25-35 deg",
        "standup": "1 week for 5 m span",
        "excav": "Top heading & bench, 1.5-3 m advance. Support after each blast; complete 10 m from face.",
        "bolts": "Systematic bolts 4 m long, spaced 1.5-2 m in crown & walls with wire mesh in crown.",
        "shotcrete": "50-100 mm in crown and 30 mm in sides.",
        "sets": "None.",
    },
    {
        "min": 21,
        "num": "Class IV",
        "desc": "Poor Rock",
        "cohesion": "100-200 kPa",
        "friction": "15-25 deg",
        "standup": "10 hours for 2.5 m span",
        "excav": "Top heading & bench, 1.0-1.5 m advance. Install support concurrently, 10 m from face.",
        "bolts": "Systematic bolts 4-5 m long, spaced 1-1.5 m in crown & walls with wire mesh.",
        "shotcrete": "100-150 mm in crown and 100 mm in sides.",
        "sets": "Light to medium ribs spaced 1.5 m where required.",
    },
    {
        "min": 0,
        "num": "Class V",
        "desc": "Very Poor Rock",
        "cohesion": "< 100 kPa",
        "friction": "< 15 deg",
        "standup": "30 minutes for 1 m span",
        "excav": "Multiple drifts, 0.5-1.5 m advance. Shotcrete immediately after blasting.",
        "bolts": "Systematic bolts 5-6 m long, spaced 1-1.5 m in crown & walls with wire mesh; bolt invert.",
        "shotcrete": "150-200 mm in crown, 150 mm in sides, and 50 mm on face.",
        "sets": "Medium to heavy ribs spaced 0.75 m with steel lagging & forepoling; close invert.",
    },
]


@dataclass
class RmrInputs:
    """Resolved engineering inputs for Bieniawski RMR89 and the approximate adjustment."""

    ucs_mpa: float = 120.0
    rqd_pct: float = 80.0
    spacing_m: float = 0.80
    persistence_rating: int = 4
    aperture_rating: int = 4
    roughness_rating: int = 5
    infilling_rating: int = 4
    weathering_rating: int = 5
    water_rating: int = 10
    excavation_type: str = "tunnel"
    favourability: str = "f"
    mrmr_blast: float = 0.97
    mrmr_stress: float = 1.00
    mrmr_weather: float = 1.00
    mrmr_orient: float = 0.90
    continuous: bool = False
    drift_span_m: float = 10.0
    measurement_details: tuple[str, ...] = (
        "UCS: supplied direct value", "RQD: supplied direct value", "Spacing: supplied direct value",
        "Groundwater: general condition", "Orientation: directly selected favourability",
    )


@dataclass
class RmrResult:
    """Computed RMR89 ratings, approximate adjustment, correlations, and support."""

    a1: float
    a2: float
    a3: float
    a4: float
    a5: float
    b_adj: int
    rmr_basic: float
    rmr89: float
    rmr89_dry: float
    mrmr: float
    rock_class: str
    class_desc: str
    cohesion_range: str
    cohesion_est_kpa: float
    friction_range: str
    friction_est_deg: float
    q_value: float
    gsi: float | None
    modulus_gpa: float
    standup_time: str
    excavation_method: str
    bolts: str
    shotcrete: str
    steel_sets: str


def clamp(val: float, low: float, high: float) -> float:
    """Clamp numeric value to [low, high]."""
    return max(low, min(high, val))


def _number(value, field: str, low: float = 0.0, high: float | None = None,
            integer: bool = False):
    """Parse a finite number within the field's bounds."""
    try:
        if isinstance(value, bool) or str(value).strip() == "":
            raise ValueError
        number = float(value)
        if not math.isfinite(number) or number < low or (high is not None and number > high):
            raise ValueError
        if integer and not number.is_integer():
            raise ValueError
    except (ValueError, TypeError, OverflowError):
        limits = f"{low:g} to {high:g}" if high is not None else f"at least {low:g}"
        kind = "integer" if integer else "number"
        raise ValueError(f"{field}: enter a finite {kind} {limits}.") from None
    return int(number) if integer else number


def _validate_inputs(inputs: RmrInputs) -> None:
    _number(inputs.ucs_mpa, "UCS")
    _number(inputs.rqd_pct, "RQD", 0, 100)
    _number(inputs.spacing_m, "Spacing", 0.001)
    for field, key in (
        ("persistence_rating", "persistence"), ("aperture_rating", "aperture"),
        ("roughness_rating", "roughness"), ("infilling_rating", "infilling"),
        ("weathering_rating", "weathering"),
    ):
        value = getattr(inputs, field)
        _number(value, field, 0, 6, integer=True)
        if value not in {rating for _, rating in DISCONTINUITY_SUBTABLES[key]}:
            raise ValueError(f"{field}: select a rating from the RMR89 table.")
    _number(inputs.water_rating, "Groundwater rating", 0, 15, integer=True)
    if inputs.water_rating not in {rating for _, rating in GROUNDWATER_STATES}:
        raise ValueError("Groundwater rating: select a rating from the RMR89 table.")
    for field, (low, high) in FACTOR_BOUNDS.items():
        _number(getattr(inputs, field), field, low, high)
    _number(inputs.drift_span_m, "Drift span", 0.5)


def _lerp(x: float, x0: float, x1: float, y0: float, y1: float) -> float:
    if x <= x0:
        return float(y0)
    if x >= x1:
        return float(y1)
    return y0 + ((x - x0) / (x1 - x0)) * (y1 - y0)


def _rate_discrete(
    value: float,
    bands: Sequence[Tuple[float, int, bool]],
    default_rating: int,
) -> int:
    """Evaluate descending discrete bands (threshold, rating, strict_gt)."""
    for threshold, rating, strict_gt in bands:
        if (value > threshold) if strict_gt else (value >= threshold):
            return rating
    return default_rating


def _rate_piecewise(value: float, points: Sequence[Tuple[float, float]]) -> float:
    """Evaluate piecewise-linear rating curve defined by ascending (x, y) pairs."""
    if value <= points[0][0]:
        return float(points[0][1])
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if value < x1:
            return _lerp(value, x0, x1, y0, y1)
    return float(points[-1][1])


def ucs_from_core_load(load_kn: float, diameter_mm: float) -> float:
    """Calculate UCS (MPa) from axial failure load (kN) and core diameter (mm)."""
    load_kn = _number(load_kn, "Core load")
    diameter_mm = _number(diameter_mm, "Core diameter", 1)
    return _number((load_kn / diameter_mm / diameter_mm) * (4000.0 / math.pi), "Computed UCS")


def ucs_from_point_load(
    load_kn: float,
    diameter_mm: float,
    k_factor: float = 24.0,
) -> Tuple[float, float]:
    """Return (Is(50) MPa, estimated UCS MPa) from a Point Load Test."""
    load_kn = _number(load_kn, "Point load")
    diameter_mm = _number(diameter_mm, "Specimen size", 1)
    k_factor = _number(k_factor, "Correlation factor", 1)
    is_raw = (load_kn / diameter_mm / diameter_mm) * 1000.0
    is_50 = is_raw * (diameter_mm / 50.0) ** 0.45
    return _number(is_50, "Computed Is(50)"), _number(k_factor * is_50, "Computed UCS")


def rqd_from_core_run(sound_pieces_m: float, total_run_m: float) -> float:
    """Calculate RQD (%) from sum of core pieces >= 10 cm and total run length."""
    sound_pieces_m = _number(sound_pieces_m, "Sound core length")
    total_run_m = _number(total_run_m, "Total core run length", 0.01)
    if sound_pieces_m > total_run_m:
        raise ValueError("Sound core length cannot exceed total core run length.")
    return (sound_pieces_m / total_run_m) * 100.0


def rqd_from_jv(jv_per_m3: float) -> float:
    """Estimate RQD from Jv using Palmström's 1982 relation, cited in his 2001 chapter."""
    jv_per_m3 = _number(jv_per_m3, "Volumetric joint count")
    return clamp(115.0 - 3.3 * jv_per_m3, 0.0, 100.0)


def spacing_from_scanline(scanline_length_m: float, joint_count: int) -> float:
    """Calculate mean discontinuity spacing (m) from scanline mapping."""
    scanline_length_m = _number(scanline_length_m, "Scanline length", 0.05)
    joint_count = _number(joint_count, "Joint count", 1, 999999, integer=True)
    return _number(scanline_length_m / float(joint_count), "Computed spacing", 0.001)


def inflow_per_10m(flow_lpm: float, observed_length_m: float) -> float:
    """Normalize measured water inflow (L/min) to a standard 10 m drift length."""
    flow_lpm = _number(flow_lpm, "Water inflow")
    observed_length_m = _number(observed_length_m, "Observed drift length", 0.1)
    return _number((flow_lpm / observed_length_m) * 10.0, "Normalized inflow")


def rate_ucs(ucs_mpa: float, continuous: bool = False) -> float:
    """A1: Bieniawski (1989) intact rock strength rating (0-15)."""
    u = _number(ucs_mpa, "UCS")
    if not continuous:
        return float(
            _rate_discrete(
                u,
                [
                    (250.0, 15, True),
                    (100.0, 12, False),
                    (50.0, 7, False),
                    (25.0, 4, False),
                    (5.0, 2, False),
                    (1.0, 1, False),
                ],
                default_rating=0,
            )
        )
    return _rate_piecewise(
        u, [(0, 0), (1, 1), (5, 2), (25, 4), (50, 7), (100, 12), (250, 15)]
    )


def rate_rqd(rqd_pct: float, continuous: bool = False) -> float:
    """A2: Bieniawski (1989) RQD rating (3-20)."""
    r = _number(rqd_pct, "RQD", 0, 100)
    if not continuous:
        return float(
            _rate_discrete(
                r,
                [(90.0, 20, False), (75.0, 17, False), (50.0, 13, False), (25.0, 8, False)],
                default_rating=3,
            )
        )
    return _rate_piecewise(r, [(0, 3), (25, 8), (50, 13), (75, 17), (90, 20)])


def rate_spacing(spacing_m: float, continuous: bool = False) -> float:
    """A3: Bieniawski (1989) discontinuity spacing rating (5-20)."""
    s = _number(spacing_m, "Spacing", 0.001)
    if not continuous:
        return float(
            _rate_discrete(
                s,
                [(2.0, 20, True), (0.6, 15, False), (0.2, 10, False), (0.06, 8, False)],
                default_rating=5,
            )
        )
    return _rate_piecewise(s, [(0.06, 5), (0.2, 10), (0.6, 15), (2.0, 20)])


def rate_groundwater_inflow(flow_per_10m_lpm: float) -> int:
    """A5: Groundwater rating (0-15) from inflow in L/min per 10 m of tunnel/drift."""
    flow_per_10m_lpm = _number(flow_per_10m_lpm, "Groundwater inflow")
    if flow_per_10m_lpm <= 0:
        return 15
    if flow_per_10m_lpm < 10:
        return 10
    if flow_per_10m_lpm <= 25:
        return 7
    if flow_per_10m_lpm <= 125:
        return 4
    return 0


def evaluate_favourability(strike_rel: str, dip_deg: float) -> str:
    """Determine Bieniawski tunnel/drift orientation favourability from strike & dip.

    strike_rel: 'perp_with' | 'perp_against' | 'parallel'
    """
    dip = _number(dip_deg, "Dip angle", 0, 90)
    if strike_rel not in ("perp_with", "perp_against", "parallel"):
        raise ValueError(f"Unknown strike relationship: {strike_rel}")
    if dip < 20.0:
        return "fair"
    if strike_rel == "perp_with":
        return "vf" if dip >= 45.0 else "f"
    if strike_rel == "perp_against":
        return "fair" if dip >= 45.0 else "uf"
    if strike_rel == "parallel":
        return "vuf" if dip >= 45.0 else "fair"
    raise ValueError(f"Unknown strike relationship: {strike_rel}")


def _rock_class(rating: float) -> dict:
    # Class limits are >80, >60, >40 and >20 for interpolated ratings.
    return next(c for c in ROCK_CLASSES if rating > c["min"] - 1)


def calculate_rmr(inputs: RmrInputs) -> RmrResult:
    """Compute RMR89, an approximate adjustment, empirical parameters, and support."""
    _validate_inputs(inputs)
    if inputs.excavation_type not in ORIENTATION_PENALTIES:
        raise ValueError(f"Invalid excavation_type: {inputs.excavation_type}")
    if inputs.favourability not in FAVOURABILITY_LABELS:
        raise ValueError(f"Invalid favourability: {inputs.favourability}")

    a1 = rate_ucs(inputs.ucs_mpa, continuous=inputs.continuous)
    a2 = rate_rqd(inputs.rqd_pct, continuous=inputs.continuous)
    a3 = rate_spacing(inputs.spacing_m, continuous=inputs.continuous)
    a4 = float(
        inputs.persistence_rating
        + inputs.aperture_rating
        + inputs.roughness_rating
        + inputs.infilling_rating
        + inputs.weathering_rating
    )
    a5 = float(inputs.water_rating)
    b_adj = ORIENTATION_PENALTIES[inputs.excavation_type][inputs.favourability]

    rmr_basic = a1 + a2 + a3 + a4 + a5
    rmr89 = clamp(rmr_basic + b_adj, 0.0, 100.0)
    rmr89_dry = a1 + a2 + a3 + a4 + 15.0

    mrmr_factor = (
        inputs.mrmr_blast * inputs.mrmr_stress * inputs.mrmr_weather * inputs.mrmr_orient
    )
    mrmr = rmr_basic * mrmr_factor

    cls = _rock_class(rmr89)
    property_cls = _rock_class(rmr_basic)
    c_est = 5.0 * rmr_basic
    phi_est = 5.0 + 0.5 * rmr_basic
    q_val = math.exp((rmr_basic - 44.0) / 9.0)
    gsi = rmr89_dry - 5.0 if rmr89_dry > 23.0 else None
    em_gpa = 2.0 * rmr_basic - 100.0 if rmr_basic > 50.0 else 10.0 ** ((rmr_basic - 10.0) / 40.0)
    tunnel = inputs.excavation_type == "tunnel" and inputs.drift_span_m == 10.0

    return RmrResult(
        a1=a1,
        a2=a2,
        a3=a3,
        a4=a4,
        a5=a5,
        b_adj=b_adj,
        rmr_basic=rmr_basic,
        rmr89=rmr89,
        rmr89_dry=rmr89_dry,
        mrmr=mrmr,
        rock_class=cls["num"],
        class_desc=cls["desc"],
        cohesion_range=property_cls["cohesion"].replace("> ", ">= ").replace("< ", "<= "),
        cohesion_est_kpa=c_est,
        friction_range=property_cls["friction"].replace("> ", ">= ").replace("< ", "<= "),
        friction_est_deg=phi_est,
        q_value=q_val,
        gsi=gsi,
        modulus_gpa=em_gpa,
        standup_time=cls["standup"] if tunnel else "",
        excavation_method=cls["excav"] if tunnel else "",
        bolts=cls["bolts"] if tunnel else "",
        shotcrete=cls["shotcrete"] if tunnel else "",
        steel_sets=cls["sets"] if tunnel else "",
    )


PRESETS: Dict[str, RmrInputs] = {
    "granite": RmrInputs(
        ucs_mpa=185.0,
        rqd_pct=92.0,
        spacing_m=1.4,
        persistence_rating=4,
        aperture_rating=6,
        roughness_rating=5,
        infilling_rating=6,
        weathering_rating=6,
        water_rating=15,
        excavation_type="tunnel",
        favourability="vf",
        mrmr_blast=0.97,
        mrmr_stress=1.00,
        mrmr_weather=1.00,
        mrmr_orient=1.00,
    ),
    "coal": RmrInputs(
        ucs_mpa=38.0,
        rqd_pct=62.0,
        spacing_m=0.35,
        persistence_rating=2,
        aperture_rating=4,
        roughness_rating=3,
        infilling_rating=2,
        weathering_rating=3,
        water_rating=10,
        excavation_type="tunnel",
        favourability="fair",
        mrmr_blast=1.00,
        mrmr_stress=0.85,
        mrmr_weather=0.75,
        mrmr_orient=0.80,
    ),
    "fault": RmrInputs(
        ucs_mpa=12.0,
        rqd_pct=18.0,
        spacing_m=0.05,
        persistence_rating=1,
        aperture_rating=1,
        roughness_rating=0,
        infilling_rating=0,
        weathering_rating=1,
        water_rating=4,
        excavation_type="tunnel",
        favourability="vuf",
        mrmr_blast=0.80,
        mrmr_stress=0.65,
        mrmr_weather=0.50,
        mrmr_orient=0.70,
    ),
    "slope": RmrInputs(
        ucs_mpa=85.0,
        rqd_pct=74.0,
        spacing_m=0.55,
        persistence_rating=2,
        aperture_rating=4,
        roughness_rating=5,
        infilling_rating=4,
        weathering_rating=3,
        water_rating=7,
        excavation_type="slope",
        favourability="fair",
        mrmr_blast=0.94,
        mrmr_stress=1.00,
        mrmr_weather=0.90,
        mrmr_orient=0.90,
    ),
}


def _joint_option(key: str, rating: int) -> str:
    """Return the first displayed option for a preset's numeric joint rating."""
    return next(f"{label} ({points})" for label, points in DISCONTINUITY_SUBTABLES[key]
                if points == rating)


def _preset_with_joint_labels(preset: RmrInputs) -> RmrInputs:
    labels = tuple(
        f"{key.capitalize()}: {_joint_option(key, rating)}"
        for key, rating in (
            ("persistence", preset.persistence_rating), ("aperture", preset.aperture_rating),
            ("roughness", preset.roughness_rating), ("infilling", preset.infilling_rating),
            ("weathering", preset.weathering_rating),
        )
    )
    return replace(preset, measurement_details=(*preset.measurement_details, *labels))


PRESETS = {key: _preset_with_joint_labels(preset) for key, preset in PRESETS.items()}


def _gsi_text(res: RmrResult) -> str:
    return f"{res.gsi:.0f}" if res.gsi is not None else "not applicable; assess Q' from joint data"


def _support_text(inputs: RmrInputs, res: RmrResult) -> str:
    notice = ("Civil tunnelling guidelines only; these are not mine support designs. "
              "They assume a 10 m horseshoe tunnel, drill and blast, and vertical stress below 25 MPa.")
    if inputs.excavation_type != "tunnel" or inputs.drift_span_m != 10.0:
        extra = " Assess SMR and failure mechanisms for slopes." if inputs.excavation_type == "slope" else ""
        return notice + "\nNo guidance is available for this structure or span." + extra
    lines = [notice, "Use for preliminary assessment only."]
    lines.extend([
        f"Stand-Up Time: {res.standup_time}",
        f"Excavation Method: {res.excavation_method}",
        f"Rock Bolts: {res.bolts}",
        f"Shotcrete: {res.shotcrete}",
        f"Steel Sets: {res.steel_sets}",
    ])
    return "\n".join(lines)


def _adjustment_text(res: RmrResult) -> str:
    return f"{res.mrmr:.1f}" + (" (outside the RMR scale)" if res.mrmr > 100 else "")


def _input_text(inputs: RmrInputs) -> str:
    water_label = next(label for label, rating in GROUNDWATER_STATES if rating == inputs.water_rating)
    lines = [
        "Input record",
        f"Rating mode: {'continuous interpolation' if inputs.continuous else 'discrete table'}",
        f"UCS: {inputs.ucs_mpa!r} MPa; RQD: {inputs.rqd_pct!r}%; spacing: {inputs.spacing_m!r} m",
        f"Joint ratings: persistence {inputs.persistence_rating}, aperture {inputs.aperture_rating}, "
        f"roughness {inputs.roughness_rating}, infilling {inputs.infilling_rating}, weathering {inputs.weathering_rating}",
        f"Groundwater rating: {inputs.water_rating} ({water_label}); structure: {inputs.excavation_type}; "
        f"orientation: {FAVOURABILITY_LABELS[inputs.favourability]}; span: {inputs.drift_span_m!r} m",
        f"Adjustment factors: blasting {inputs.mrmr_blast!r}, stress {inputs.mrmr_stress!r}, "
        f"weathering {inputs.mrmr_weather!r}, orientation {inputs.mrmr_orient!r}",
    ]
    lines.extend(inputs.measurement_details or (
        "Measurement methods: supplied resolved values; original measurements not recorded.",
    ))
    return "\n".join(lines)


def format_report(inputs: RmrInputs, res: RmrResult) -> str:
    """Format a human-readable mining engineering RMR report."""
    lines = [
        "=" * 64,
        f"  MINING ROCK MASS RATING (RMR89) REPORT  |  {res.rock_class}: {res.class_desc}",
        "=" * 64,
        f"  A1. Intact Strength (UCS {inputs.ucs_mpa:.1f} MPa) : {res.a1:5.1f} / 15",
        f"  A2. RQD ({inputs.rqd_pct:.1f}%)                    : {res.a2:5.1f} / 20",
        f"  A3. Spacing ({inputs.spacing_m:.2f} m)               : {res.a3:5.1f} / 20",
        f"  A4. Discontinuity Condition          : {res.a4:5.1f} / 30",
        f"  A5. Groundwater                      : {res.a5:5.1f} / 15",
        "-" * 64,
        f"  Basic RMR (A1+A2+A3+A4+A5)           : {res.rmr_basic:5.1f}",
        f"  Dry basic RMR (A1+A2+A3+A4+15)       : {res.rmr89_dry:5.1f}",
        f"  B. Orientation ({inputs.excavation_type}, {FAVOURABILITY_LABELS[inputs.favourability]}): {res.b_adj:+d}",
        f"  FINAL RMR89                          : {res.rmr89:5.1f} / 100",
        f"  {ADJUSTMENT_LABEL}: {_adjustment_text(res)}",
        f"  {ADJUSTMENT_NOTE}",
        "-" * 64,
        "  Empirical correlations and ranges (basic RMR):",
        f"    Cohesion (c)       : {res.cohesion_range}  (~{res.cohesion_est_kpa:.0f} kPa)",
        f"    Friction Angle     : {res.friction_range}  (~{res.friction_est_deg:.1f} deg)",
        f"    Barton Q-Value Est : {res.q_value:.2f}",
        f"    Hoek-Brown GSI Est : {_gsi_text(res)}",
        f"    Deform. Modulus Em : {res.modulus_gpa:.1f} GPa",
        "-" * 64,
        _support_text(inputs, res),
        "-" * 64,
        _input_text(inputs),
        "=" * 64,
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Interactive Terminal CLI
# ---------------------------------------------------------------------------

class _GoBack(Exception):
    pass


class _CliHistory:
    def __init__(self):
        self.answers = []
        self.index = 0
        self.replaying = False


class _CliOutput:
    """Hide replayed output until the question being revised is reached."""

    def __init__(self, history, stream):
        self.history = history
        self.stream = stream

    def write(self, text):
        if self.history.replaying:
            return len(text)
        return self.stream.write(text)

    def flush(self):
        self.stream.flush()


def _begin_cli_question():
    if _cli_history is not None and _cli_history.index == len(_cli_history.answers):
        _cli_history.replaying = False


_cli_history = None


def _read_cli(prompt):
    while True:
        if _cli_history is not None and _cli_history.index < len(_cli_history.answers):
            return _cli_history.answers[_cli_history.index]
        raw = input(prompt).strip()
        if raw.lower() == "back" and _cli_history is not None:
            if _cli_history.answers:
                raise _GoBack
            print("  There is no previous answer.")
            continue
        return raw


def _accept_cli(raw):
    if _cli_history is not None:
        if _cli_history.index == len(_cli_history.answers):
            _cli_history.answers.append(raw)
        _cli_history.index += 1


def _prompt_float(prompt: str, default: float, min_val: float = 0.0,
                  max_val: float | None = None) -> float:
    _begin_cli_question()
    while True:
        raw = _read_cli(f"{prompt} (e.g. {default}): ")
        try:
            value = _number(raw, prompt.strip(), min_val, max_val)
            _accept_cli(raw)
            return value
        except ValueError as exc:
            print(f"  {exc}")


def _prompt_int(prompt: str, default: int, min_val: int = 1, max_val: int = 999999,
                allow_default: bool = False) -> int:
    _begin_cli_question()
    while True:
        raw = _read_cli(f"{prompt} [{'Enter = ' if allow_default else 'e.g. '}{default}]: ")
        try:
            val = default if not raw and allow_default else int(raw)
            if not (min_val <= val <= max_val):
                print(f"  Enter an integer between {min_val} and {max_val}.")
                continue
            _accept_cli(raw)
            return val
        except ValueError:
            print("  Please enter a valid integer.")


def _prompt_choice(title: str, options: Sequence[Tuple[str, object]], default_idx: int = 0):
    _begin_cli_question()
    print(f"\n{title}")
    for i, (label, _) in enumerate(options, start=1):
        marker = "*" if (i - 1) == default_idx else " "
        print(f"  {marker}{i}. {label}")
    idx = _prompt_int("Select option", default_idx + 1, 1, len(options), allow_default=True) - 1
    return options[idx][1]


def _run_cli_once() -> None:
    """Run an interactive terminal-based RMR calculator with simple sub-calculators."""
    print(f"\nMINING RMR89 CALCULATOR (Pure Python CLI) | {ADJUSTMENT_LABEL}")
    print("Enter accepts the starred menu option. Type back to revise the previous answer.\n")
    mode = _prompt_choice("Start calculation:", [("Custom calculation", "c"), ("Preset", "p")])
    if mode == "p":
        key = _prompt_choice(
            "Select Mining Preset:",
            [
                ("Hard Granite Drift (Class I)", "granite"),
                ("Bedded Coal Roof (Class III)", "coal"),
                ("Shear / Fault Zone (Class V)", "fault"),
                ("Open-Pit Bench Slope (Class IV)", "slope"),
            ],
            default_idx=0,
        )
        preset = PRESETS[key]
        print("\n" + format_report(preset, calculate_rmr(preset)))
        return

    continuous = _prompt_choice(
        "Rating Mode:",
        [("Bieniawski (1989) Discrete Table", False), ("Continuous Interpolation", True)],
        default_idx=0,
    )

    # A1: Strength
    a1_mode = _prompt_choice(
        "A1. Intact Rock Strength Method:",
        [
            ("Direct UCS (MPa)", "direct"),
            ("Core Failure Load P (kN) & Diameter d (mm)", "core"),
            ("Point Load Test P (kN) & Size De (mm)", "plt"),
            ("ISRM Field Hammer Grade (R0-R6)", "field"),
        ],
        default_idx=0,
    )
    if a1_mode == "direct":
        ucs = _prompt_float("  UCS (MPa)", 120.0, 0.0)
        ucs_detail = "UCS: direct measurement"
    elif a1_mode == "core":
        load_kn = _prompt_float("  Failure Load P (kN)", 250.0, 0.0)
        diam_mm = _prompt_float("  Core Diameter d (mm)", 54.0, 1.0)
        ucs = ucs_from_core_load(load_kn, diam_mm)
        ucs_detail = f"UCS: core load {load_kn!r} kN, diameter {diam_mm!r} mm"
        print(f"  -> Computed UCS = {ucs:.1f} MPa")
    elif a1_mode == "plt":
        load_kn = _prompt_float("  Point Load P (kN)", 12.0, 0.0)
        diam_mm = _prompt_float("  Specimen Size De (mm)", 50.0, 1.0)
        k_fac = _prompt_float("  Correlation factor k (UCS = k * Is50)", 24.0, 1.0)
        is50, ucs = ucs_from_point_load(load_kn, diam_mm, k_fac)
        ucs_detail = f"UCS: point load {load_kn!r} kN, equivalent diameter {diam_mm!r} mm, k {k_fac!r}"
        print(f"  -> Is(50) = {is50:.2f} MPa, Est. UCS = {ucs:.1f} MPa")
    else:
        grade = _prompt_choice(
            "  Select ISRM Field Grade:",
            [(f"{k}: {desc}", k) for k, (desc, val) in ISRM_FIELD_GRADES.items()],
            default_idx=1,
        )
        ucs = ISRM_FIELD_GRADES[grade][1]
        ucs_detail = f"UCS: ISRM field grade {grade} (representative value)"

    # A2: RQD
    a2_mode = _prompt_choice(
        "A2. RQD Method:",
        [
            ("Direct RQD (%)", "direct"),
            ("Drill Core Run (sum of pieces >=10 cm / run length)", "core"),
            ("Volumetric Joint Count Jv (joints/m^3, Palmstrom)", "jv"),
        ],
        default_idx=0,
    )
    if a2_mode == "direct":
        rqd = _prompt_float("  RQD (%)", 80.0, 0.0, 100.0)
        rqd_detail = "RQD: direct measurement"
    elif a2_mode == "core":
        sound = _prompt_float("  Sum of core pieces >= 10 cm (m)", 1.2, 0.0)
        total = _prompt_float("  Total core run length (m)", 1.5, max(0.01, sound))
        rqd = rqd_from_core_run(sound, total)
        rqd_detail = f"RQD: sound pieces {sound!r} m, total run {total!r} m"
        print(f"  -> Computed RQD = {rqd:.1f}%")
    else:
        jv = _prompt_float("  Volumetric joint count Jv (joints/m^3)", 10.0, 0.0)
        rqd = rqd_from_jv(jv)
        rqd_detail = f"RQD: volumetric joint count {jv!r} per m^3"
        print(f"  -> Computed RQD = {rqd:.1f}%")

    # A3: Spacing
    a3_mode = _prompt_choice(
        "A3. Discontinuity Spacing Method:",
        [
            ("Direct mean spacing (m)", "direct"),
            ("Scanline mapping (scanline length / joint count)", "scanline"),
        ],
        default_idx=0,
    )
    if a3_mode == "direct":
        spacing = _prompt_float("  Mean joint spacing (m)", 0.80, 0.001)
        spacing_detail = "Spacing: direct measurement"
    else:
        slen = _prompt_float("  Scanline length (m)", 10.0, 0.05)
        max_count = int(min(999999, slen * 1000))
        cnt = _prompt_int("  Number of joints intersected", 12, 1, max_count)
        spacing = spacing_from_scanline(slen, cnt)
        spacing_detail = f"Spacing: scanline {slen!r} m, {cnt} intersections"
        print(f"  -> Computed mean spacing = {spacing:.2f} m")

    # A4: Discontinuity condition
    print("\nA4. Condition of Discontinuities (5 sub-ratings):")
    joint_details = []
    def joint_rating(title, key, default):
        options = [(label, (label, rating)) for label, rating in DISCONTINUITY_SUBTABLES[key]]
        label, rating = _prompt_choice(title, options, default)
        joint_details.append(f"{key.capitalize()}: {label}")
        return rating

    pers = joint_rating("  Persistence (length):", "persistence", 1)
    aper = joint_rating("  Separation (aperture):", "aperture", 2)
    rough = joint_rating("  Roughness:", "roughness", 1)
    infill = joint_rating("  Infilling (gouge):", "infilling", 1)
    weath = joint_rating("  Weathering:", "weathering", 1)

    # A5: Groundwater
    a5_mode = _prompt_choice(
        "A5. Groundwater Input:",
        [
            ("General condition", "state"),
            ("Measured water inflow (L/min over drift length)", "inflow"),
        ],
        default_idx=0,
    )
    if a5_mode == "state":
        water_r = _prompt_choice("  Select groundwater condition:", GROUNDWATER_STATES, 1)
        water_detail = "Groundwater: general condition"
    else:
        q_lpm = _prompt_float("  Measured inflow (L/min)", 8.0, 0.0)
        obs_m = _prompt_float("  Observed drift length (m)", 10.0, 0.1)
        q10 = inflow_per_10m(q_lpm, obs_m)
        water_r = rate_groundwater_inflow(q10)
        water_detail = f"Groundwater: {q_lpm!r} L/min over {obs_m!r} m"
        print(f"  -> Normalized inflow = {q10:.1f} L/min per 10 m -> rating {water_r}")

    # B: Orientation
    exc_type = _prompt_choice(
        "B. Mine Structure Type:",
        [
            ("Underground Mine Drift / Tunnel", "tunnel"),
            ("Surface Plant Foundation", "foundation"),
            ("Open-Pit Bench / Slope", "slope"),
        ],
        default_idx=0,
    )
    ori_mode = _prompt_choice(
        "Orientation Evaluation:",
        [("From Strike & Dip", "calc"), ("Select Favourability Directly", "direct")],
        default_idx=0,
    ) if exc_type == "tunnel" else "direct"
    if ori_mode == "calc":
        srel = _prompt_choice(
            "  Strike relative to excavation advance:",
            [
                ("Perpendicular — Drive WITH dip", "perp_with"),
                ("Perpendicular — Drive AGAINST dip", "perp_against"),
                ("Parallel to axis", "parallel"),
            ],
            default_idx=1,
        )
        dip = _prompt_float("  Dip angle (0-90 deg)", 35.0, 0.0, 90.0)
        fav = evaluate_favourability(srel, dip)
        orientation_detail = f"Orientation: {STRIKE_LABELS[srel]}, dip {dip!r} degrees"
        print(f"  -> Evaluated favourability: {FAVOURABILITY_LABELS[fav]}")
    else:
        fav = _prompt_choice(
            "  Select favourability:",
            [(v, k) for k, v in FAVOURABILITY_LABELS.items()],
            default_idx=1,
        )
        orientation_detail = "Orientation: directly selected favourability"

    span_m = _prompt_float("\nTunnel span (m)", 10.0, 0.5) if exc_type == "tunnel" else 10.0
    print(f"\n{ADJUSTMENT_LABEL}\n{ADJUSTMENT_NOTE}")
    f_b = _prompt_float("  Blasting factor Fb", 0.97, *FACTOR_BOUNDS["mrmr_blast"])
    f_s = _prompt_float("  Induced stress factor Fs", 1.00, *FACTOR_BOUNDS["mrmr_stress"])
    f_w = _prompt_float("  Weathering factor Fw", 1.00, *FACTOR_BOUNDS["mrmr_weather"])
    f_o = _prompt_float("  Joint orientation factor Fo", 0.90, *FACTOR_BOUNDS["mrmr_orient"])

    inputs = RmrInputs(
        ucs_mpa=ucs,
        rqd_pct=rqd,
        spacing_m=spacing,
        persistence_rating=pers,
        aperture_rating=aper,
        roughness_rating=rough,
        infilling_rating=infill,
        weathering_rating=weath,
        water_rating=water_r,
        excavation_type=exc_type,
        favourability=fav,
        mrmr_blast=f_b,
        mrmr_stress=f_s,
        mrmr_weather=f_w,
        mrmr_orient=f_o,
        continuous=continuous,
        drift_span_m=span_m,
        measurement_details=(ucs_detail, rqd_detail, spacing_detail, water_detail, orientation_detail,
                             *joint_details),
    )
    print("\n" + format_report(inputs, calculate_rmr(inputs)))


def run_cli() -> None:
    """Run the terminal calculator, allowing backtracking and clean interruption."""
    global _cli_history
    _cli_history = _CliHistory()
    try:
        while True:
            try:
                with redirect_stdout(_CliOutput(_cli_history, sys.stdout)):
                    _run_cli_once()
                return
            except _GoBack:
                _cli_history.answers.pop()
                _cli_history.index = 0
                _cli_history.replaying = True
    except (KeyboardInterrupt, EOFError):
        print("\nCalculation cancelled.")
    finally:
        _cli_history = None


# ---------------------------------------------------------------------------
# Pure Python Tkinter Desktop GUI
# ---------------------------------------------------------------------------

def build_gui(root):
    """Build and attach the pure-Python Tkinter RMR89 GUI to root."""
    import tkinter as tk
    from tkinter import ttk

    class RmrGui:
        def __init__(self, root: tk.Tk) -> None:
            self.root = root
            self._loading_preset = False
            self.root.title(f"Mining RMR89 Calculator | {ADJUSTMENT_LABEL}")
            self.root.geometry("1080x760")
            self.root.minsize(820, 620)

            self._init_vars()
            self._build_layout()
            self.recalc()

        def _init_vars(self) -> None:
            self.rating_mode = tk.StringVar(value="discrete")
            self.a1_method = tk.StringVar(value="direct")
            self.ucs_direct = tk.StringVar(value=120.0)
            self.core_load_kn = tk.StringVar(value=250.0)
            self.core_diam_mm = tk.StringVar(value=54.0)
            self.plt_load_kn = tk.StringVar(value=12.0)
            self.plt_diam_mm = tk.StringVar(value=50.0)
            self.plt_k = tk.StringVar(value=24.0)
            self.field_grade = tk.StringVar(value="R5")

            self.a2_method = tk.StringVar(value="direct")
            self.rqd_direct = tk.StringVar(value=80.0)
            self.rqd_sound_m = tk.StringVar(value=1.2)
            self.rqd_run_m = tk.StringVar(value=1.5)
            self.rqd_jv = tk.StringVar(value=10.0)

            self.a3_method = tk.StringVar(value="direct")
            self.spacing_direct = tk.StringVar(value=0.80)
            self.scan_len_m = tk.StringVar(value=10.0)
            self.scan_cnt = tk.StringVar(value=12)

            self.cond_pers = tk.StringVar(value="1 - 3 m (4)")
            self.cond_aper = tk.StringVar(value="0.1 - 1.0 mm (4)")
            self.cond_rough = tk.StringVar(value="Rough (5)")
            self.cond_infill = tk.StringVar(value="Hard filling < 5 mm (4)")
            self.cond_weath = tk.StringVar(value="Slightly weathered (5)")

            self.a5_method = tk.StringVar(value="state")
            self.water_state = tk.StringVar(value="Damp (< 10 L/min per 10 m) [10]")
            self.inflow_lpm = tk.StringVar(value=8.0)
            self.inflow_len_m = tk.StringVar(value=10.0)

            self.exc_type = tk.StringVar(value="tunnel")
            self.ori_mode = tk.StringVar(value="calc")
            self.strike_rel = tk.StringVar(value="perp_against")
            self.dip_deg = tk.StringVar(value=35.0)
            self.direct_fav = tk.StringVar(value="f")
            self.drift_span_m = tk.StringVar(value=10.0)

            self.mrmr_blast = tk.StringVar(value=0.97)
            self.mrmr_stress = tk.StringVar(value=1.00)
            self.mrmr_weather = tk.StringVar(value=1.00)
            self.mrmr_orient = tk.StringVar(value=0.90)

            for var in (
                self.rating_mode, self.a1_method, self.ucs_direct, self.core_load_kn,
                self.core_diam_mm, self.plt_load_kn, self.plt_diam_mm, self.plt_k,
                self.field_grade, self.a2_method, self.rqd_direct, self.rqd_sound_m,
                self.rqd_run_m, self.rqd_jv, self.a3_method, self.spacing_direct,
                self.scan_len_m, self.scan_cnt, self.cond_pers, self.cond_aper,
                self.cond_rough, self.cond_infill, self.cond_weath, self.a5_method,
                self.water_state, self.inflow_lpm, self.inflow_len_m, self.exc_type,
                self.ori_mode, self.strike_rel, self.dip_deg, self.direct_fav,
                self.drift_span_m, self.mrmr_blast, self.mrmr_stress,
                self.mrmr_weather, self.mrmr_orient,
            ):
                var.trace_add("write", lambda *_: self.recalc())

        def _build_layout(self) -> None:
            top = ttk.Frame(self.root, padding=(12, 8))
            top.pack(fill="x")
            ttk.Label(top, text="Rock Mass Rating (RMR89)", font=("Segoe UI", 15, "bold")).pack(side="left")
            self.preset_buttons = {}
            for label, key in [("Granite", "granite"), ("Coal", "coal"), ("Fault", "fault"), ("Slope", "slope")]:
                button = ttk.Button(top, text=label, command=lambda k=key: self.apply_preset(k))
                button.pack(side="left", padx=3)
                self.preset_buttons[key] = button
            body = ttk.PanedWindow(self.root, orient="horizontal")
            body.pack(fill="both", expand=True, padx=10, pady=(0, 10))
            self._scroll_panes = []
            def pane(weight, with_footer=False):
                outer = ttk.Frame(body)
                body.add(outer, weight=weight)
                canvas = tk.Canvas(outer, highlightthickness=0, yscrollincrement=20)
                vertical = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
                horizontal = ttk.Scrollbar(outer, orient="horizontal", command=canvas.xview)
                canvas.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
                canvas.grid(row=0, column=0, sticky="nsew")
                vertical.grid(row=0, column=1, sticky="ns")
                horizontal.grid(row=1, column=0, sticky="ew")
                if with_footer:
                    self._results_footer = ttk.Frame(outer, padding=(8, 6))
                    self._results_footer.grid(row=2, column=0, columnspan=2, sticky="ew")
                outer.rowconfigure(0, weight=1)
                outer.columnconfigure(0, weight=1)
                frame = ttk.Frame(canvas, padding=8)
                item = canvas.create_window(0, 0, window=frame, anchor="nw")
                def resize(_event=None):
                    width = max(canvas.winfo_width(), frame.winfo_reqwidth())
                    canvas.itemconfigure(item, width=width)
                    canvas.configure(scrollregion=canvas.bbox("all"))
                frame.bind("<Configure>", resize)
                canvas.bind("<Configure>", resize)
                self._scroll_panes.append((frame, canvas))
                return frame
            left = pane(3)
            right = pane(2, with_footer=True)
            def wheel(event):
                widget = event.widget
                while widget is not None:
                    for frame, canvas in self._scroll_panes:
                        if widget == frame or widget == canvas:
                            num = getattr(event, "num", 0)
                            raw_delta = getattr(event, "delta", 0)
                            delta = (-1 if num == 4 else 1 if num == 5 else
                                     -max(1, abs(raw_delta) // 120) if raw_delta > 0 else
                                     max(1, abs(raw_delta) // 120) if raw_delta < 0 else 0)
                            if delta:
                                canvas.yview_scroll(delta * 3, "units")
                            return "break"
                    widget = getattr(widget, "master", None)
            def scroll_over_select(event):
                wheel(event)
                return "break"
            self._scroll_over_select = scroll_over_select
            self.root.bind_all("<MouseWheel>", wheel, add="+")
            self.root.bind_all("<Button-4>", wheel, add="+")
            self.root.bind_all("<Button-5>", wheel, add="+")
            self._build_inputs(left)
            self._build_results(right)

        def _build_inputs(self, parent) -> None:
            def section(title):
                box = ttk.LabelFrame(parent, text=title, padding=8)
                box.pack(fill="x", pady=(0, 8))
                box.columnconfigure(1, weight=1)
                return box
            def entry(box, row, label, var):
                ttk.Label(box, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8), pady=2)
                ttk.Entry(box, textvariable=var, width=14).grid(row=row, column=1, sticky="ew", pady=2)
            def radios(box, row, var, choices):
                group = ttk.Frame(box)
                group.grid(row=row, column=0, columnspan=2, sticky="w")
                for label, value in choices:
                    ttk.Radiobutton(group, text=label, variable=var, value=value).pack(anchor="w")
            def select(box, row, label, var, values):
                ttk.Label(box, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8))
                combo = ttk.Combobox(box, textvariable=var, values=values, state="readonly", width=23)
                combo.grid(row=row, column=1, sticky="ew", pady=2)
                # Widget bindings run before the TCombobox class wheel binding.
                for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                    combo.bind(event, self._scroll_over_select)
            box = section("Rating mode")
            radios(box, 0, self.rating_mode, [("Discrete table", "discrete"), ("Continuous interpolation", "continuous")])
            box = section("A1. Intact rock strength")
            radios(box, 0, self.a1_method, [("Direct UCS", "direct"), ("Core load", "core"),
                                           ("Point load test", "plt"), ("ISRM field grade", "field")])
            entry(box, 1, "Direct UCS (MPa)", self.ucs_direct)
            entry(box, 2, "Core load (kN)", self.core_load_kn)
            entry(box, 3, "Core diameter (mm)", self.core_diam_mm)
            entry(box, 4, "Point load (kN)", self.plt_load_kn)
            entry(box, 5, "Equivalent diameter (mm)", self.plt_diam_mm)
            entry(box, 6, "Correlation factor k", self.plt_k)
            select(box, 7, "Field grade", self.field_grade, list(ISRM_FIELD_GRADES))
            self.a1_calc_lbl = ttk.Label(box)
            self.a1_calc_lbl.grid(row=8, column=0, columnspan=2, sticky="w")
            box = section("A2. Rock quality designation")
            radios(box, 0, self.a2_method, [("Direct RQD", "direct"), ("Core run", "core"), ("Joint count", "jv")])
            entry(box, 1, "Direct RQD (%)", self.rqd_direct)
            entry(box, 2, "Sound pieces (m)", self.rqd_sound_m)
            entry(box, 3, "Total run (m)", self.rqd_run_m)
            entry(box, 4, "Jv (joints/m^3)", self.rqd_jv)
            self.a2_calc_lbl = ttk.Label(box)
            self.a2_calc_lbl.grid(row=5, column=0, columnspan=2, sticky="w")
            box = section("A3. Discontinuity spacing")
            radios(box, 0, self.a3_method, [("Direct spacing", "direct"), ("Scanline", "scanline")])
            entry(box, 1, "Spacing (m)", self.spacing_direct)
            entry(box, 2, "Scanline length (m)", self.scan_len_m)
            entry(box, 3, "Joint count", self.scan_cnt)
            self.a3_calc_lbl = ttk.Label(box)
            self.a3_calc_lbl.grid(row=4, column=0, columnspan=2, sticky="w")
            box = section("A4. Joint condition")
            self.a4_map = {}
            for row, (label, var, key) in enumerate([
                ("Persistence", self.cond_pers, "persistence"), ("Aperture", self.cond_aper, "aperture"),
                ("Roughness", self.cond_rough, "roughness"), ("Infilling", self.cond_infill, "infilling"),
                ("Weathering", self.cond_weath, "weathering"),
            ]):
                self.a4_map[key] = {f"{txt} ({pts})": pts for txt, pts in DISCONTINUITY_SUBTABLES[key]}
                select(box, row, label, var, list(self.a4_map[key]))
            box = section("A5. Groundwater")
            radios(box, 0, self.a5_method, [("General condition", "state"), ("Measured inflow", "inflow")])
            self.water_map = {f"{txt} [{pts}]": pts for txt, pts in GROUNDWATER_STATES}
            select(box, 1, "Condition", self.water_state, list(self.water_map))
            entry(box, 2, "Inflow (L/min)", self.inflow_lpm)
            entry(box, 3, "Observed length (m)", self.inflow_len_m)
            self.a5_calc_lbl = ttk.Label(box)
            self.a5_calc_lbl.grid(row=4, column=0, columnspan=2, sticky="w")
            box = section("B. Structure and orientation")
            select(box, 0, "Structure", self.exc_type, ["tunnel", "foundation", "slope"])
            radios(box, 1, self.ori_mode, [("From strike and dip", "calc"), ("Direct favourability", "direct")])
            radios(box, 2, self.strike_rel, [(label, key) for key, label in STRIKE_LABELS.items()])
            entry(box, 3, "Dip (degrees)", self.dip_deg)
            radios(box, 4, self.direct_fav, [(label, key) for key, label in FAVOURABILITY_LABELS.items()])
            entry(box, 5, "Tunnel span (m)", self.drift_span_m)
            box = section(ADJUSTMENT_LABEL)
            for row, (label, var) in enumerate([
                ("Blasting (0.80-1.00)", self.mrmr_blast), ("Stress (0.65-1.10)", self.mrmr_stress),
                ("Weathering (0.50-1.00)", self.mrmr_weather), ("Orientation (0.70-1.00)", self.mrmr_orient),
            ]):
                entry(box, row, label, var)
            ttk.Label(box, text=ADJUSTMENT_NOTE, wraplength=330).grid(row=4, column=0, columnspan=2, sticky="w")

        def _build_results(self, parent) -> None:
            score_box = ttk.LabelFrame(parent, text="Live RMR89 score", padding=10)
            score_box.pack(fill="x", pady=(0, 8))
            self.score_lbl = ttk.Label(score_box, font=("Segoe UI", 22, "bold"))
            self.score_lbl.pack(anchor="w")
            self.class_lbl = ttk.Label(score_box, wraplength=340, justify="left")
            self.class_lbl.pack(anchor="w")
            self.gauge_canvas = tk.Canvas(score_box, height=28, highlightthickness=0)
            self.gauge_canvas.pack(fill="x")
            self.summary_lbl = ttk.Label(score_box, wraplength=340, justify="left")
            self.summary_lbl.pack(anchor="w")
            self.bars_canvas = tk.Canvas(parent, height=145, highlightthickness=0)
            self.bars_canvas.pack(fill="x", pady=(0, 8))
            corr = ttk.LabelFrame(parent, text="Basic RMR correlations", padding=10)
            corr.pack(fill="x", pady=(0, 8))
            self.corr_lbl = ttk.Label(corr, wraplength=340, justify="left")
            self.corr_lbl.pack(anchor="w")
            supp = ttk.LabelFrame(parent, text="Stability and support guidance", padding=10)
            supp.pack(fill="x", pady=(0, 8))
            self.supp_lbl = ttk.Label(supp, wraplength=340, justify="left")
            self.supp_lbl.pack(anchor="w")
            self.report_button = ttk.Button(self._results_footer, text="Show full input report", command=self._show_report)
            self.report_button.pack(fill="x")

        def _show_report(self):
            inputs = self._resolve_inputs()
            report = format_report(inputs, calculate_rmr(inputs))
            window = tk.Toplevel(self.root)
            window.title("RMR89 report")
            window.geometry("700x550")
            scroll = ttk.Scrollbar(window)
            scroll.pack(side="right", fill="y")
            body = tk.Text(window, wrap="word", yscrollcommand=scroll.set)
            body.pack(fill="both", expand=True)
            scroll.configure(command=body.yview)
            body.insert("1.0", report)
            body.configure(state="disabled")

        def _resolve_inputs(self) -> RmrInputs:
            def field(var, name, low=0.0, high=None, integer=False):
                return _number(var.get(), name, low, high, integer)

            def selection(mapping, var, name):
                try:
                    return mapping[var.get()]
                except KeyError:
                    raise ValueError(f"{name}: select a valid option.") from None

            a1m = self.a1_method.get()
            if a1m == "direct":
                ucs = field(self.ucs_direct, "UCS")
                a1_text = f"UCS: {ucs:.1f} MPa"
            elif a1m == "core":
                p = field(self.core_load_kn, "Core load")
                d = field(self.core_diam_mm, "Core diameter", 1)
                ucs = ucs_from_core_load(p, d)
                a1_text = f"UCS: {ucs:.1f} MPa"
            elif a1m == "plt":
                p = field(self.plt_load_kn, "Point load")
                d = field(self.plt_diam_mm, "Specimen size", 1)
                k = field(self.plt_k, "Correlation factor", 1)
                is50, ucs = ucs_from_point_load(p, d, k)
                a1_text = f"Is50={is50:.2f} | UCS={ucs:.1f} MPa"
            else:
                ucs = selection(ISRM_FIELD_GRADES, self.field_grade, "Field grade")[1]
                a1_text = f"{self.field_grade.get()} (~{ucs:.0f} MPa)"

            a2m = self.a2_method.get()
            if a2m == "direct":
                rqd = field(self.rqd_direct, "RQD", 0, 100)
            elif a2m == "core":
                sound = field(self.rqd_sound_m, "Sound core length")
                total = field(self.rqd_run_m, "Total core run length", 0.01)
                rqd = rqd_from_core_run(sound, total)
            else:
                rqd = rqd_from_jv(field(self.rqd_jv, "Volumetric joint count"))

            if self.a3_method.get() == "direct":
                spacing = field(self.spacing_direct, "Spacing", 0.001)
            else:
                slen = field(self.scan_len_m, "Scanline length", 0.05)
                count = field(self.scan_cnt, "Joint count", 1, 999999, integer=True)
                spacing = spacing_from_scanline(slen, count)

            if self.a5_method.get() == "state":
                water_r = selection(self.water_map, self.water_state, "Groundwater condition")
                water_text = f"Rating: {water_r} / 15"
            else:
                flow = field(self.inflow_lpm, "Water inflow")
                length = field(self.inflow_len_m, "Observed drift length", 0.1)
                q10 = inflow_per_10m(flow, length)
                water_r = rate_groundwater_inflow(q10)
                water_text = f"{q10:.1f} L/min/10m -> {water_r}"

            if self.ori_mode.get() == "calc":
                if self.exc_type.get() != "tunnel":
                    raise ValueError("Orientation mode: select direct for slopes and foundations.")
                dip = field(self.dip_deg, "Dip angle", 0, 90)
                fav = evaluate_favourability(self.strike_rel.get(), dip)
            else:
                fav = self.direct_fav.get()

            factors = {
                key: field(getattr(self, key), label, *FACTOR_BOUNDS[key])
                for key, label in (
                    ("mrmr_blast", "Blasting factor"), ("mrmr_stress", "Stress factor"),
                    ("mrmr_weather", "Weathering factor"), ("mrmr_orient", "Orientation factor"),
                )
            }
            span = field(self.drift_span_m, "Drift span", 0.5)
            self.a1_calc_lbl.config(text=a1_text)
            self.a2_calc_lbl.config(text=f"RQD: {rqd:.1f}%")
            self.a3_calc_lbl.config(text=f"Spacing: {spacing:.2f} m")
            self.a5_calc_lbl.config(text=water_text)
            ucs_detail = {
                "direct": "UCS: supplied direct value",
                "core": f"UCS: core load {self.core_load_kn.get()} kN, diameter {self.core_diam_mm.get()} mm",
                "plt": f"UCS: point load {self.plt_load_kn.get()} kN, equivalent diameter {self.plt_diam_mm.get()} mm, k {self.plt_k.get()}",
                "field": f"UCS: ISRM field grade {self.field_grade.get()} (representative value)",
            }[a1m]
            rqd_detail = {
                "direct": "RQD: supplied direct value",
                "core": f"RQD: sound pieces {self.rqd_sound_m.get()} m, total run {self.rqd_run_m.get()} m",
                "jv": f"RQD: volumetric joint count {self.rqd_jv.get()} per m^3",
            }[a2m]
            spacing_detail = ("Spacing: supplied direct value" if self.a3_method.get() == "direct" else
                              f"Spacing: scanline {self.scan_len_m.get()} m, {self.scan_cnt.get()} intersections")
            water_detail = ("Groundwater: general condition" if self.a5_method.get() == "state" else
                            f"Groundwater: {self.inflow_lpm.get()} L/min over {self.inflow_len_m.get()} m")
            orientation_detail = ("Orientation: directly selected favourability" if self.ori_mode.get() == "direct" else
                                  f"Orientation: {STRIKE_LABELS[self.strike_rel.get()]}, dip {self.dip_deg.get()} degrees")
            joint_details = (
                f"Persistence: {self.cond_pers.get()}", f"Aperture: {self.cond_aper.get()}",
                f"Roughness: {self.cond_rough.get()}", f"Infilling: {self.cond_infill.get()}",
                f"Weathering: {self.cond_weath.get()}",
            )
            return RmrInputs(
                ucs_mpa=ucs, rqd_pct=rqd, spacing_m=spacing,
                persistence_rating=selection(self.a4_map["persistence"], self.cond_pers, "Persistence"),
                aperture_rating=selection(self.a4_map["aperture"], self.cond_aper, "Aperture"),
                roughness_rating=selection(self.a4_map["roughness"], self.cond_rough, "Roughness"),
                infilling_rating=selection(self.a4_map["infilling"], self.cond_infill, "Infilling"),
                weathering_rating=selection(self.a4_map["weathering"], self.cond_weath, "Weathering"),
                water_rating=water_r, excavation_type=self.exc_type.get(), favourability=fav,
                continuous=(self.rating_mode.get() == "continuous"), drift_span_m=span,
                measurement_details=(ucs_detail, rqd_detail, spacing_detail, water_detail, orientation_detail,
                                     *joint_details),
                **factors,
            )

        def recalc(self) -> None:
            if self._loading_preset:
                return
            if self.exc_type.get() != "tunnel" and self.ori_mode.get() != "direct":
                self.ori_mode.set("direct")
            try:
                inputs = self._resolve_inputs()
                res = calculate_rmr(inputs)
            except (ValueError, OverflowError) as exc:
                self.score_lbl.config(text="Invalid input")
                self.class_lbl.config(text=str(exc))
                for label in (self.summary_lbl, self.corr_lbl, self.supp_lbl,
                              self.a1_calc_lbl, self.a2_calc_lbl, self.a3_calc_lbl, self.a5_calc_lbl):
                    label.config(text="")
                self.gauge_canvas.delete("all")
                self.bars_canvas.delete("all")
                self.report_button.state(["disabled"])
                return
            self.report_button.state(["!disabled"])
            self.score_lbl.config(text=f"{res.rmr89:.1f} / 100")
            self.class_lbl.config(
                text=f"{res.rock_class} - {res.class_desc} ({FAVOURABILITY_LABELS[inputs.favourability]})"
            )
            self.summary_lbl.config(
                text=(f"Basic RMR: {res.rmr_basic:.1f}   |   Orient (B): {res.b_adj:+d}\n"
                      f"{ADJUSTMENT_LABEL}: {_adjustment_text(res)}")
            )
            self.corr_lbl.config(
                text=(
                    f"Cohesion (c)   : {res.cohesion_range} (~{res.cohesion_est_kpa:.0f} kPa)\n"
                    f"Friction Angle : {res.friction_range} (~{res.friction_est_deg:.1f} deg)\n"
                    f"Q estimate     : {res.q_value:.2f} | GSI: {_gsi_text(res)}\n"
                    f"Rock Modulus Em: {res.modulus_gpa:.1f} GPa"
                )
            )
            self.supp_lbl.config(text=_support_text(inputs, res))
            self._draw_gauge(res.rmr89)
            self._draw_bars(res)

        def _draw_gauge(self, rmr: float) -> None:
            c = self.gauge_canvas
            c.delete("all")
            w = max(240, c.winfo_width() or 360)
            zones = [
                (0, 20, "#dc2626"),
                (20, 40, "#ea580c"),
                (40, 60, "#eab308"),
                (60, 80, "#22c55e"),
                (80, 100, "#15803d"),
            ]
            for start, end, color in zones:
                c.create_rectangle(w * start / 100, 4, w * end / 100, 20, fill=color, outline="")
            x = w * clamp(rmr, 0.0, 100.0) / 100.0
            c.create_polygon(x - 5, 2, x + 5, 2, x, 10, fill="#111827")
            c.create_line(x, 4, x, 24, width=2, fill="#111827")

        def _draw_bars(self, res: RmrResult) -> None:
            c = self.bars_canvas
            c.delete("all")
            w = max(260, c.winfo_width() or 360)
            items = [
                ("A1 Strength", res.a1, 15, "#2563eb"),
                ("A2 RQD", res.a2, 20, "#0891b2"),
                ("A3 Spacing", res.a3, 20, "#0d9488"),
                ("A4 Condition", res.a4, 30, "#7c3aed"),
                ("A5 Water", res.a5, 15, "#0284c7"),
            ]
            for idx, (label, val, max_v, color) in enumerate(items):
                y = 8 + idx * 27
                c.create_text(4, y + 8, text=label, anchor="w", font=("Segoe UI", 9))
                bar_x0 = 100
                bar_w = max(80, w - 175)
                c.create_rectangle(bar_x0, y + 2, bar_x0 + bar_w, y + 16, fill="#e5e7eb", outline="")
                c.create_rectangle(
                    bar_x0, y + 2, bar_x0 + bar_w * (val / max_v), y + 16, fill=color, outline=""
                )
                c.create_text(
                    bar_x0 + bar_w + 8, y + 9,
                    text=f"{val:.1f}/{max_v}", anchor="w", font=("Consolas", 9),
                )

        def apply_preset(self, key: str) -> None:
            p = PRESETS[key]
            self._loading_preset = True
            self.rating_mode.set("continuous" if p.continuous else "discrete")
            self.drift_span_m.set(p.drift_span_m)
            self.a1_method.set("direct")
            self.a2_method.set("direct")
            self.a3_method.set("direct")
            self.a5_method.set("state")
            self.ucs_direct.set(p.ucs_mpa)
            self.rqd_direct.set(p.rqd_pct)
            self.spacing_direct.set(p.spacing_m)

            self.cond_pers.set(_joint_option("persistence", p.persistence_rating))
            self.cond_aper.set(_joint_option("aperture", p.aperture_rating))
            self.cond_rough.set(_joint_option("roughness", p.roughness_rating))
            self.cond_infill.set(_joint_option("infilling", p.infilling_rating))
            self.cond_weath.set(_joint_option("weathering", p.weathering_rating))
            for txt, pts in GROUNDWATER_STATES:
                if pts == p.water_rating:
                    self.water_state.set(f"{txt} [{pts}]")
                    break
            self.exc_type.set(p.excavation_type)
            self.ori_mode.set("direct")
            self.direct_fav.set(p.favourability)
            self.mrmr_blast.set(p.mrmr_blast)
            self.mrmr_stress.set(p.mrmr_stress)
            self.mrmr_weather.set(p.mrmr_weather)
            self.mrmr_orient.set(p.mrmr_orient)
            self._loading_preset = False
            self.recalc()

    return RmrGui(root)


def launch_gui() -> None:
    """Launch the pure-Python Tkinter RMR89 desktop calculator."""
    import tkinter as tk

    root = tk.Tk()
    build_gui(root)
    root.mainloop()


def main() -> None:
    parser = argparse.ArgumentParser(description=f"Mining RMR89 Calculator | {ADJUSTMENT_LABEL}")
    parser.add_argument("--cli", action="store_true", help="Run interactive terminal CLI")
    parser.add_argument(
        "--preset",
        choices=list(PRESETS.keys()),
        help="Calculate and print report for a built-in mining preset",
    )
    args = parser.parse_args()

    if args.preset:
        p = PRESETS[args.preset]
        print(format_report(p, calculate_rmr(p)))
    elif args.cli:
        run_cli()
    else:
        launch_gui()


if __name__ == "__main__":
    main()
