"""Tests for the standard-library RMR89 calculator."""

import contextlib
from dataclasses import replace
import io
import math
import unittest
from unittest.mock import patch

try:
    import tkinter as tk
except ImportError:
    tk = None

import rmr_calculator as rmr

class TestReferenceTables(unittest.TestCase):
    def test_strength_ranges(self):
        self.assertEqual([c["num"] for c in rmr.ROCK_CLASSES],
                         ["Class I", "Class II", "Class III", "Class IV", "Class V"])
        self.assertEqual([c["cohesion"] for c in rmr.ROCK_CLASSES],
                         ["> 400 kPa", "300-400 kPa", "200-300 kPa", "100-200 kPa", "< 100 kPa"])
        self.assertEqual([c["friction"] for c in rmr.ROCK_CLASSES],
                         ["> 45 deg", "35-45 deg", "25-35 deg", "15-25 deg", "< 15 deg"])

    def test_field_grade_descriptions(self):
        self.assertEqual(rmr.ISRM_FIELD_GRADES, {
            "R6": ("Extremely strong (>250 MPa, chipped only by hammer)", 275.0),
            "R5": ("Very strong (100-250 MPa, many hammer blows)", 175.0),
            "R4": ("Strong (50-100 MPa, >1 hammer blow)", 75.0),
            "R3": ("Medium strong (25-50 MPa, 1 firm blow)", 37.0),
            "R2": ("Weak (5-25 MPa, peeled by knife with difficulty)", 15.0),
            "R1": ("Very weak (1-5 MPa, easily peeled by knife)", 3.0),
            "R0": ("Extremely weak (<1 MPa, indented by thumbnail)", 0.5),
        })


class TestRmrCalculations(unittest.TestCase):
    def test_exact_support_wording(self):
        notice = ("Civil tunnelling guidelines only; these are not mine support designs. "
                  "They assume a 10 m horseshoe tunnel, drill and blast, and vertical stress below 25 MPa.\n"
                  "Use for preliminary assessment only.\n")
        cases = (
            (rmr.PRESETS["granite"],
             "Stand-Up Time: 20 years for 15 m span\n"
             "Excavation Method: Full face; 3 m advance.\n"
             "Rock Bolts: Generally no support required except occasional spot bolting.\n"
             "Shotcrete: None.\nSteel Sets: None."),
            (replace(rmr.PRESETS["granite"], water_rating=0),
             "Stand-Up Time: 1 year for 10 m span\n"
             "Excavation Method: Full face, 1.0-1.5 m advance. Complete support 20 m from face.\n"
             "Rock Bolts: Locally, bolts in crown 3 m long, spaced 2.5 m with occasional wire mesh.\n"
             "Shotcrete: 50 mm in crown where required.\nSteel Sets: None."),
            (rmr.PRESETS["coal"],
             "Stand-Up Time: 1 week for 5 m span\n"
             "Excavation Method: Top heading & bench, 1.5-3 m advance. Support after each blast; complete 10 m from face.\n"
             "Rock Bolts: Systematic bolts 4 m long, spaced 1.5-2 m in crown & walls with wire mesh in crown.\n"
             "Shotcrete: 50-100 mm in crown and 30 mm in sides.\nSteel Sets: None."),
            (replace(rmr.PRESETS["coal"], favourability="vuf"),
             "Stand-Up Time: 10 hours for 2.5 m span\n"
             "Excavation Method: Top heading & bench, 1.0-1.5 m advance. Install support concurrently, 10 m from face.\n"
             "Rock Bolts: Systematic bolts 4-5 m long, spaced 1-1.5 m in crown & walls with wire mesh.\n"
             "Shotcrete: 100-150 mm in crown and 100 mm in sides.\n"
             "Steel Sets: Light to medium ribs spaced 1.5 m where required."),
            (rmr.PRESETS["fault"],
             "Stand-Up Time: 30 minutes for 1 m span\n"
             "Excavation Method: Multiple drifts, 0.5-1.5 m advance. Shotcrete immediately after blasting.\n"
             "Rock Bolts: Systematic bolts 5-6 m long, spaced 1-1.5 m in crown & walls with wire mesh; bolt invert.\n"
             "Shotcrete: 150-200 mm in crown, 150 mm in sides, and 50 mm on face.\n"
             "Steel Sets: Medium to heavy ribs spaced 0.75 m with steel lagging & forepoling; close invert."),
        )
        for inputs, expected in cases:
            result = rmr.calculate_rmr(inputs)
            with self.subTest(rock_class=result.rock_class):
                self.assertEqual(rmr._support_text(inputs, result), notice + expected)

    def test_simple_subcalculators(self):
        self.assertAlmostEqual(rmr.ucs_from_core_load(250, 54), 250000 / (math.pi * 27**2))
        is50, ucs = rmr.ucs_from_point_load(12, 50, 24)
        self.assertAlmostEqual(is50, 4.8)
        self.assertAlmostEqual(ucs, 115.2)
        self.assertAlmostEqual(rmr.ucs_from_point_load(12, 100)[0], 1.2 * 2**0.45)
        self.assertAlmostEqual(rmr.rqd_from_core_run(1.2, 1.5), 80)
        self.assertAlmostEqual(rmr.rqd_from_jv(10), 82)
        self.assertEqual(rmr.rqd_from_jv(0), 100)
        self.assertEqual(rmr.rqd_from_jv(100), 0)
        self.assertAlmostEqual(rmr.spacing_from_scanline(10, 12), 10 / 12)
        self.assertEqual(rmr.rate_groundwater_inflow(rmr.inflow_per_10m(15, 5)), 4)

    def test_discrete_ratings_and_presets(self):
        granite = rmr.calculate_rmr(rmr.PRESETS["granite"])
        self.assertEqual((granite.a1, granite.a2, granite.a3, granite.a4, granite.a5),
                         (12, 20, 15, 27, 15))
        self.assertEqual((granite.rmr89, granite.rock_class), (89, "Class I"))
        fault = rmr.calculate_rmr(rmr.PRESETS["fault"])
        self.assertEqual((fault.rmr_basic, fault.b_adj, fault.rmr89), (17, -12, 5))
        self.assertEqual(fault.rock_class, "Class V")
        slope = rmr.calculate_rmr(rmr.PRESETS["slope"])
        self.assertEqual((slope.b_adj, slope.rmr89, slope.rock_class), (-25, 30, "Class IV"))

    def test_preset_correlations(self):
        for key, basic, gsi, q, modulus in (
            ("slope", 55, 58, 3.39, 10.0),
            ("coal", 51, 51, 2.18, 2.0),
        ):
            with self.subTest(preset=key):
                res = rmr.calculate_rmr(rmr.PRESETS[key])
                self.assertEqual(res.rmr_basic, basic)
                self.assertEqual(res.gsi, gsi)
                self.assertAlmostEqual(res.q_value, q, places=2)
                self.assertAlmostEqual(res.modulus_gpa, modulus)
                self.assertEqual(res.cohesion_range, "200-300 kPa")
                self.assertEqual(res.friction_range, "25-35 deg")
                self.assertEqual(res.cohesion_est_kpa, 5 * basic)
                self.assertEqual(res.friction_est_deg, 5 + 0.5 * basic)
        self.assertEqual(rmr.calculate_rmr(rmr.PRESETS["fault"]).gsi, 23)

    def test_orientation_does_not_change_correlations(self):
        original = rmr.PRESETS["coal"]
        a = rmr.calculate_rmr(replace(original, favourability="vf"))
        b = rmr.calculate_rmr(replace(original, favourability="vuf"))
        self.assertNotEqual(a.rmr89, b.rmr89)
        for name in ("gsi", "q_value", "modulus_gpa", "cohesion_range",
                     "cohesion_est_kpa", "friction_range", "friction_est_deg"):
            self.assertEqual(getattr(a, name), getattr(b, name), name)
        self.assertEqual(a.rock_class, "Class III")
        self.assertEqual(b.rock_class, "Class IV")

    def test_dry_gsi_ignores_water_and_orientation(self):
        p = rmr.PRESETS["slope"]
        a = rmr.calculate_rmr(p)
        b = rmr.calculate_rmr(replace(p, water_rating=15, favourability="vf"))
        self.assertEqual(a.rmr89_dry, 63)
        self.assertEqual(a.gsi, b.gsi)
        self.assertNotEqual(a.q_value, b.q_value)

    def test_gsi_threshold_and_q_suggestion(self):
        p = replace(rmr.PRESETS["fault"], ucs_mpa=0.5, persistence_rating=0,
                    aperture_rating=0, roughness_rating=0, infilling_rating=0,
                    weathering_rating=0)
        res = rmr.calculate_rmr(p)
        self.assertEqual(res.rmr89_dry, 23)
        self.assertIsNone(res.gsi)
        report = rmr.format_report(p, res)
        self.assertIn("not applicable", report)
        self.assertIn("Q'", report)
        self.assertEqual(rmr.calculate_rmr(replace(p, weathering_rating=1)).gsi, 19)

    def test_modulus_branches(self):
        low = rmr.calculate_rmr(rmr.PRESETS["fault"])
        self.assertAlmostEqual(low.modulus_gpa, 10 ** ((17 - 10) / 40))
        high = rmr.calculate_rmr(rmr.PRESETS["granite"])
        self.assertEqual(high.modulus_gpa, 2 * 89 - 100)

    def test_support_context_and_span(self):
        p = rmr.PRESETS["coal"]
        a = rmr.calculate_rmr(replace(p, drift_span_m=10))
        b = rmr.calculate_rmr(replace(p, drift_span_m=6))
        self.assertTrue(a.bolts)
        self.assertEqual((b.bolts, b.shotcrete, b.standup_time, b.excavation_method), ("", "", "", ""))
        self.assertNotIn("Warning: span", rmr.format_report(replace(p, drift_span_m=10), a))
        report = rmr.format_report(replace(p, drift_span_m=6), b)
        for text in ("10 m horseshoe", "No guidance is available", "civil tunnelling".capitalize()):
            self.assertIn(text, report)
        self.assertNotIn("Stand-Up Time:", report)
        for text in ("Civil tunnelling", "not mine support designs", "drill and blast", "below 25 MPa"):
            self.assertIn(text, rmr.format_report(p, a))
        for structure in ("slope", "foundation"):
            with self.subTest(structure=structure):
                p = replace(rmr.PRESETS["coal"], excavation_type=structure)
                res = rmr.calculate_rmr(p)
                self.assertEqual((res.standup_time, res.excavation_method, res.bolts,
                                  res.shotcrete, res.steel_sets), ("", "", "", "", ""))
                report = rmr.format_report(p, res)
                for text in ("Stand-Up Time", "Excavation Method", "Rock Bolts", "Shotcrete"):
                    self.assertNotIn(text, report)
                if structure == "slope":
                    self.assertIn("SMR", report)

    def test_adjustment_label_and_formula(self):
        p = rmr.PRESETS["coal"]
        res = rmr.calculate_rmr(p)
        self.assertAlmostEqual(res.mrmr, 51 * 1 * 0.85 * 0.75 * 0.8)
        report = rmr.format_report(p, res)
        self.assertIn("MRMR-style adjustment (approximate)", report)
        self.assertIn("True Laubscher MRMR uses Laubscher's own rating system", report)
        self.assertNotIn("Laubscher MRMR (Mining Adjusted)", report)

    def test_continuous_interpolation_boundaries(self):
        self.assertEqual(rmr.rate_ucs(250, continuous=True), 15)
        self.assertEqual(rmr.rate_rqd(50, continuous=True), 13)
        self.assertEqual(rmr.rate_spacing(0.2, continuous=True), 10)
        self.assertEqual(rmr.rate_spacing(0.6, continuous=True), 15)
        self.assertAlmostEqual(rmr.rate_rqd(62.5, continuous=True), 15)

    def test_orientation_favourability(self):
        for strike, dip, expected in (
            ("perp_with", 60, "vf"), ("perp_with", 30, "f"),
            ("perp_against", 60, "fair"), ("perp_against", 30, "uf"),
            ("parallel", 70, "vuf"), ("parallel", 30, "fair"),
            ("parallel", 10, "fair"),
        ):
            self.assertEqual(rmr.evaluate_favourability(strike, dip), expected)
        with self.assertRaises(ValueError):
            rmr.evaluate_favourability("unknown", 10)

    def test_invalid_inputs_are_rejected(self):
        p = rmr.PRESETS["coal"]
        for field, value in (
            ("ucs_mpa", float("nan")), ("ucs_mpa", float("inf")),
            ("ucs_mpa", -1), ("ucs_mpa", ""), ("rqd_pct", 101),
            ("rqd_pct", -1), ("spacing_m", 0), ("drift_span_m", 0),
            ("mrmr_blast", 0.79), ("mrmr_stress", 1.11),
            ("mrmr_weather", float("-inf")), ("mrmr_orient", ""),
            ("water_rating", 8), ("persistence_rating", 5),
            ("excavation_type", "other"), ("favourability", "other"),
        ):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                rmr.calculate_rmr(replace(p, **{field: value}))

    def test_invalid_subcalculator_inputs(self):
        for function, args in (
            (rmr.ucs_from_core_load, (-1, 54)),
            (rmr.ucs_from_point_load, (12, 0)),
            (rmr.rqd_from_core_run, (2, 1)),
            (rmr.rqd_from_jv, (-1,)),
            (rmr.spacing_from_scanline, (1, 1.5)),
            (rmr.inflow_per_10m, (float("inf"), 10)),
            (rmr.rate_rqd, (101,)),
            (rmr.rate_spacing, (-1,)),
            (rmr.evaluate_favourability, ("parallel", 91)),
        ):
            with self.subTest(function=function.__name__), self.assertRaises(ValueError):
                function(*args)


class TestCli(unittest.TestCase):
    def test_float_reprompts(self):
        output = io.StringIO()
        with patch("builtins.input", side_effect=["", "nan", "inf", "-1", "101", "75"]):
            with contextlib.redirect_stdout(output):
                self.assertEqual(rmr._prompt_float("RQD", 80, 0, 100), 75)
        self.assertEqual(output.getvalue().count("RQD:"), 5)

    def test_integer_reprompts(self):
        with patch("builtins.input", side_effect=["", "nan", "-1", "4", "2"]):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rmr._prompt_int("Choice", 1, 1, 3), 2)

    def test_slope_preset_menu(self):
        output = io.StringIO()
        with patch("builtins.input", side_effect=["2", "4"]):
            with contextlib.redirect_stdout(output):
                rmr.run_cli()
        self.assertIn("Open-Pit Bench Slope (Class IV)", output.getvalue())
        self.assertIn("Class IV: Poor Rock", output.getvalue())


@unittest.skipIf(tk is None, "Tkinter is unavailable")
class TestGui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"Tk display unavailable: {exc}") from exc
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def test_coal_correlations_text(self):
        gui = rmr.build_gui(self.root)
        gui.preset_buttons["coal"].invoke()
        self.assertEqual(gui.corr_lbl.cget("text"),
                         "Cohesion (c)   : 200-300 kPa (~255 kPa)\n"
                         "Friction Angle : 25-35 deg (~30.5 deg)\n"
                         "Q estimate     : 2.18 | GSI: 51\n"
                         "Rock Modulus Em: 2.0 GPa")

    def test_gauge_bands(self):
        gui = rmr.build_gui(self.root)
        canvas = gui.gauge_canvas
        self.root.update_idletasks()
        rectangles = [item for item in canvas.find_all() if canvas.type(item) == "rectangle"]
        self.assertEqual([canvas.itemcget(item, "fill") for item in rectangles],
                         ["#dc2626", "#ea580c", "#eab308", "#22c55e", "#15803d"])
        coords = [canvas.coords(item) for item in rectangles]
        self.assertEqual(len(coords), 5)
        width = coords[-1][2]
        self.assertGreater(width, 0)
        for index, (x0, y0, x1, y1) in enumerate(coords):
            self.assertAlmostEqual(x0, width * index / 5)
            self.assertAlmostEqual(x1, width * (index + 1) / 5)
            self.assertEqual((y0, y1), (4, 20))

    def test_report_button_opens_report(self):
        gui = rmr.build_gui(self.root)
        gui.preset_buttons["coal"].invoke()
        inputs = gui._resolve_inputs()
        expected = rmr.format_report(inputs, rmr.calculate_rmr(inputs))
        before = set(self.root.winfo_children())
        gui.report_button.invoke()
        windows = [w for w in self.root.winfo_children()
                   if w not in before and isinstance(w, tk.Toplevel)]
        self.assertEqual(len(windows), 1)
        try:
            texts = [w for w in windows[0].winfo_children() if isinstance(w, tk.Text)]
            self.assertEqual(len(texts), 1)
            self.assertEqual(texts[0].get("1.0", "end-1c"), expected)
        finally:
            windows[0].destroy()

    def test_presets_and_methods(self):
        gui = rmr.build_gui(self.root)
        for key in rmr.PRESETS:
            gui.rating_mode.set("continuous")
            gui.drift_span_m.set("6")
            gui.preset_buttons[key].invoke()
            self.assertIn("/ 100", gui.score_lbl.cget("text"))
            self.assertEqual(gui.rating_mode.get(), "discrete")
            self.assertEqual(float(gui.drift_span_m.get()), 10)
            actual = gui._resolve_inputs()
            expected = rmr.PRESETS[key]
            self.assertEqual(rmr.calculate_rmr(actual), rmr.calculate_rmr(expected))
            self.assertEqual(rmr.format_report(actual, rmr.calculate_rmr(actual)),
                             rmr.format_report(expected, rmr.calculate_rmr(expected)))
        gui.apply_preset("coal")
        gui.a1_method.set("plt")
        gui.a2_method.set("jv")
        gui.a3_method.set("scanline")
        gui.a5_method.set("inflow")
        gui.ori_mode.set("calc")
        gui.recalc()
        self.assertIn("/ 100", gui.score_lbl.cget("text"))

    def test_dropdown_wheel_and_invalid_selections(self):
        from tkinter import ttk

        gui = rmr.build_gui(self.root)
        self.root.deiconify()
        self.root.update()

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        try:
            combo = next(w for w in descendants(self.root) if isinstance(w, ttk.Combobox))
            before = combo.get()
            combo.event_generate("<MouseWheel>", delta=-120)
            self.root.update()
            self.assertEqual(combo.get(), before)
            combo.event_generate("<MouseWheel>", delta=120)
            self.root.update()
            self.assertEqual(combo.get(), before)
            for var, label in ((gui.cond_pers, "Persistence"), (gui.water_state, "Groundwater")):
                original = var.get()
                var.set("invalid")
                self.assertEqual(gui.score_lbl.cget("text"), "Invalid input")
                self.assertIn(label, gui.class_lbl.cget("text"))
                var.set(original)
            gui.a1_method.set("field")
            gui.field_grade.set("invalid")
            self.assertIn("Field grade", gui.class_lbl.cget("text"))
            gui.field_grade.set("R3")
            self.assertIn("/ 100", gui.score_lbl.cget("text"))
        finally:
            self.root.withdraw()

    def test_field_grade_values(self):
        gui = rmr.build_gui(self.root)
        gui.a1_method.set("field")
        for grade, expected in (("R0", 0.5), ("R1", 3), ("R2", 15), ("R3", 37),
                                ("R4", 75), ("R5", 175), ("R6", 275)):
            with self.subTest(grade=grade):
                gui.field_grade.set(grade)
                inputs = gui._resolve_inputs()
                self.assertEqual(inputs.ucs_mpa, expected)
                self.assertIn(f"field grade {grade}", inputs.measurement_details[0])

    def test_continuous_mode(self):
        gui = rmr.build_gui(self.root)
        gui.ucs_direct.set("75")
        gui.rqd_direct.set("60")
        gui.spacing_direct.set("0.4")
        gui.rating_mode.set("continuous")
        result = rmr.calculate_rmr(gui._resolve_inputs())
        self.assertAlmostEqual(result.a1, 9.5)
        self.assertAlmostEqual(result.a2, 14.6)
        self.assertAlmostEqual(result.a3, 12.5)
        gui.rating_mode.set("discrete")
        result = rmr.calculate_rmr(gui._resolve_inputs())
        self.assertEqual((result.a1, result.a2, result.a3), (7, 13, 10))

    def test_input_methods_against_hand_calculations(self):
        gui = rmr.build_gui(self.root)
        gui.ucs_direct.set("80")
        self.assertEqual(gui._resolve_inputs().ucs_mpa, 80)
        gui.a1_method.set("core")
        gui.core_load_kn.set("100")
        gui.core_diam_mm.set("50")
        self.assertAlmostEqual(gui._resolve_inputs().ucs_mpa, 160 / math.pi)
        gui.a1_method.set("plt")
        gui.plt_load_kn.set("12")
        gui.plt_diam_mm.set("100")
        gui.plt_k.set("24")
        self.assertAlmostEqual(gui._resolve_inputs().ucs_mpa, 28.8 * 2**0.45)
        gui.a1_method.set("field")
        gui.field_grade.set("R4")
        self.assertEqual(gui._resolve_inputs().ucs_mpa, 75)

        gui.rqd_direct.set("70")
        self.assertEqual(gui._resolve_inputs().rqd_pct, 70)
        gui.a2_method.set("core")
        gui.rqd_sound_m.set("1.2")
        gui.rqd_run_m.set("1.5")
        self.assertAlmostEqual(gui._resolve_inputs().rqd_pct, 80)
        gui.a2_method.set("jv")
        gui.rqd_jv.set("10")
        self.assertEqual(gui._resolve_inputs().rqd_pct, 82)

        gui.spacing_direct.set("0.4")
        self.assertEqual(gui._resolve_inputs().spacing_m, 0.4)
        gui.a3_method.set("scanline")
        gui.scan_len_m.set("12")
        gui.scan_cnt.set("8")
        self.assertEqual(gui._resolve_inputs().spacing_m, 1.5)

        gui.water_state.set("Wet (10 - 25 L/min per 10 m) [7]")
        self.assertEqual(gui._resolve_inputs().water_rating, 7)
        gui.a5_method.set("inflow")
        gui.inflow_lpm.set("15")
        gui.inflow_len_m.set("5")
        self.assertEqual(gui._resolve_inputs().water_rating, 4)
        gui.ori_mode.set("calc")
        gui.strike_rel.set("perp_against")
        gui.dip_deg.set("35")
        self.assertEqual(gui._resolve_inputs().favourability, "uf")
        gui.ori_mode.set("direct")
        gui.direct_fav.set("vf")
        self.assertEqual(gui._resolve_inputs().favourability, "vf")

    def test_report_button_stays_visible(self):
        window = tk.Toplevel(self.root)
        window.geometry("1080x760")
        try:
            gui = rmr.build_gui(window)
            window.update()
            results_canvas = gui._scroll_panes[1][1]
            for position in (0, 1):
                results_canvas.yview_moveto(position)
                window.update()
                button = gui.report_button
                self.assertTrue(button.winfo_ismapped())
                self.assertGreaterEqual(button.winfo_rooty(), window.winfo_rooty())
                self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                     window.winfo_rooty() + window.winfo_height())
            self.assertNotIn("Basic RMR correlations", gui.corr_lbl.cget("text"))
        finally:
            window.destroy()

    def test_structure_switches_to_direct(self):
        gui = rmr.build_gui(self.root)
        for structure in ("slope", "foundation"):
            gui.exc_type.set(structure)
            gui.ori_mode.set("calc")
            self.assertEqual(gui.ori_mode.get(), "direct")
            self.assertIn("/ 100", gui.score_lbl.cget("text"))

    def test_invalid_fields_clear_and_recover(self):
        gui = rmr.build_gui(self.root)
        for value in ("", "nan", "inf", "-1", "101"):
            with self.subTest(value=value):
                gui.rqd_direct.set(value)
                self.assertEqual(gui.score_lbl.cget("text"), "Invalid input")
                self.assertIn("RQD", gui.class_lbl.cget("text"))
                self.assertEqual(gui.corr_lbl.cget("text"), "")
                self.assertEqual(gui.supp_lbl.cget("text"), "")
                self.assertFalse(gui.gauge_canvas.find_all())
                self.assertFalse(gui.bars_canvas.find_all())
                gui.rqd_direct.set("80")
                self.assertIn("/ 100", gui.score_lbl.cget("text"))
        gui.mrmr_blast.set("1.2")
        self.assertIn("Blasting factor", gui.class_lbl.cget("text"))
        gui.mrmr_blast.set("0.97")
        gui.dip_deg.set("91")
        self.assertIn("Dip angle", gui.class_lbl.cget("text"))


class TestSourceBoundaries(unittest.TestCase):
    """Bieniawski 1989, Tables 4.1, 4.2 and 4.4. Endpoints use the documented tie rules."""

    def check_bands(self, function, rows):
        for boundary, below, at, above in rows:
            for value, expected in ((math.nextafter(boundary, -math.inf), below),
                                    (boundary, at), (math.nextafter(boundary, math.inf), above)):
                with self.subTest(function=function.__name__, value=value):
                    self.assertEqual(function(value), expected)

    def test_strength_bands(self):
        self.check_bands(rmr.rate_ucs, [
            (1, 0, 1, 1), (5, 1, 2, 2), (25, 2, 4, 4),
            (50, 4, 7, 7), (100, 7, 12, 12), (250, 12, 12, 15)])

    def test_rqd_bands(self):
        self.check_bands(rmr.rate_rqd, [
            (25, 3, 8, 8), (50, 8, 13, 13), (75, 13, 17, 17), (90, 17, 20, 20)])
        self.assertEqual(rmr.rate_rqd(0), 3)
        self.assertEqual(rmr.rate_rqd(100), 20)

    def test_spacing_bands(self):
        self.check_bands(rmr.rate_spacing, [
            (0.06, 5, 8, 8), (0.2, 8, 10, 10), (0.6, 10, 15, 15), (2, 15, 15, 20)])

    def test_inflow_bands(self):
        self.assertEqual(rmr.rate_groundwater_inflow(0), 15)
        self.assertEqual(rmr.rate_groundwater_inflow(math.nextafter(0, 1)), 10)
        self.check_bands(rmr.rate_groundwater_inflow, [
            (10, 10, 7, 7), (25, 7, 7, 4), (125, 4, 4, 0)])

    def test_joint_and_water_ratings(self):
        expected = {
            "persistence": [6, 4, 2, 1, 0], "aperture": [6, 5, 4, 1, 0],
            "roughness": [6, 5, 3, 1, 0], "infilling": [6, 4, 2, 2, 0],
            "weathering": [6, 5, 3, 1, 0],
        }
        for key, ratings in expected.items():
            self.assertEqual([v for _, v in rmr.DISCONTINUITY_SUBTABLES[key]], ratings)
        self.assertEqual([v for _, v in rmr.GROUNDWATER_STATES], [15, 10, 7, 4, 0])

    def test_class_boundaries(self):
        for boundary, lower, upper in ((20, "Class V", "Class IV"), (40, "Class IV", "Class III"),
                                       (60, "Class III", "Class II"), (80, "Class II", "Class I")):
            for value, expected in ((boundary - 0.01, lower), (boundary, lower), (boundary + 0.01, upper)):
                with self.subTest(value=value):
                    self.assertEqual(rmr._rock_class(value)["num"], expected)
        self.assertEqual(rmr._rock_class(0)["num"], "Class V")
        self.assertEqual(rmr._rock_class(100)["num"], "Class I")

    def test_orientation_penalties(self):
        expected = {
            "tunnel": [0, -2, -5, -10, -12],
            "foundation": [0, -2, -7, -15, -25],
            "slope": [0, -5, -25, -50, -60],
        }
        for structure, penalties in expected.items():
            for fav, penalty in zip(("vf", "f", "fair", "uf", "vuf"), penalties):
                p = replace(rmr.PRESETS["granite"], excavation_type=structure, favourability=fav)
                with self.subTest(structure=structure, fav=fav):
                    self.assertEqual(rmr.calculate_rmr(p).b_adj, penalty)

    def test_tunnel_dip_boundaries(self):
        for strike, expected in (
            ("perp_with", ("fair", "f", "f", "vf")),
            ("perp_against", ("fair", "uf", "uf", "fair")),
            ("parallel", ("fair", "fair", "fair", "vuf")),
        ):
            for dip, fav in zip((19.99, 20, 44.99, 45), expected):
                self.assertEqual(rmr.evaluate_favourability(strike, dip), fav)
            self.assertEqual(rmr.evaluate_favourability(strike, 90), expected[-1])

    def test_support_classes(self):
        cases = [
            (rmr.PRESETS["granite"], "Class I", "20 years", "Full face", "spot bolting", "None", "None"),
            (replace(rmr.PRESETS["granite"], water_rating=0), "Class II",
             "1 year", "Full face", "3 m long", "50 mm", "None"),
            (rmr.PRESETS["coal"], "Class III", "1 week", "Top heading", "4 m long", "50-100 mm", "None"),
            (replace(rmr.PRESETS["coal"], favourability="vuf"), "Class IV",
             "10 hours", "Top heading", "4-5 m long", "100-150 mm", "Light to medium"),
            (rmr.PRESETS["fault"], "Class V", "30 minutes", "Multiple drifts", "5-6 m long",
             "150-200 mm", "Medium to heavy"),
        ]
        for p, cls, *details in cases:
            with self.subTest(cls=cls):
                res = rmr.calculate_rmr(p)
                self.assertEqual(res.rock_class, cls)
                for actual, expected in zip((res.standup_time, res.excavation_method, res.bolts,
                                             res.shotcrete, res.steel_sets), details):
                    self.assertIn(expected, actual)

    def test_adjustment_outside_scale(self):
        p = replace(rmr.PRESETS["granite"], ucs_mpa=300, rqd_pct=100, spacing_m=3,
                    persistence_rating=6, aperture_rating=6, roughness_rating=6,
                    infilling_rating=6, weathering_rating=6, mrmr_blast=1,
                    mrmr_stress=1.1, mrmr_weather=1, mrmr_orient=1)
        res = rmr.calculate_rmr(p)
        self.assertAlmostEqual(res.mrmr, 110)
        self.assertIn("outside the RMR scale", rmr.format_report(p, res))


class TestFullCli(unittest.TestCase):
    def run_answers(self, answers):
        output = io.StringIO()
        with patch("builtins.input", side_effect=answers), contextlib.redirect_stdout(output):
            rmr.run_cli()
        return output.getvalue()

    def test_custom_measured_flow(self):
        answers = ["1", "", "3", "12", "50", "24", "2", "1.2", "1.5", "2", "10", "12",
                   "", "", "", "", "", "2", "15", "5", "1", "1", "2", "35", "10",
                   "0.97", "1", "1", "0.9"]
        report = self.run_answers(answers)
        for text in ("point load 12.0 kN", "equivalent diameter 50.0 mm", "k 24.0",
                     "sound pieces 1.2 m", "total run 1.5 m", "scanline 10.0 m",
                     "15.0 L/min over 5.0 m", "drive against dip", "dip 35.0 degrees",
                     "Rating mode: discrete", "Joint ratings:", "Adjustment factors:"):
            self.assertIn(text, report)

    def test_back_and_enter(self):
        output = self.run_answers(["2", "back", "2", "4"])
        self.assertIn("Class IV: Poor Rock", output)
        self.assertIn("Class I: Very Good Rock", self.run_answers(["2", ""]))

    def test_back_displays_only_previous_question(self):
        output = io.StringIO()
        answers = iter(["2", "back", "2", "4"])
        screens = []

        def answer(prompt):
            print(prompt, end="")
            screens.append(output.getvalue())
            output.seek(0)
            output.truncate()
            return next(answers)

        with patch("builtins.input", side_effect=answer), contextlib.redirect_stdout(output):
            rmr.run_cli()
        self.assertEqual(screens[2], "\nStart calculation:\n"
                         "  *1. Custom calculation\n"
                         "   2. Preset\n"
                         "Select option [Enter = 1]: ")

    def test_cancel(self):
        for exc in (EOFError, KeyboardInterrupt):
            with self.subTest(exc=exc):
                self.assertIn("Calculation cancelled", self.run_answers(exc))


class TestReportText(unittest.TestCase):
    def test_slope_exact_report(self):
        p = rmr.PRESETS["slope"]
        expected = """================================================================
  MINING ROCK MASS RATING (RMR89) REPORT  |  Class IV: Poor Rock
================================================================
  A1. Intact Strength (UCS 85.0 MPa) :   7.0 / 15
  A2. RQD (74.0%)                    :  13.0 / 20
  A3. Spacing (0.55 m)               :  10.0 / 20
  A4. Discontinuity Condition          :  18.0 / 30
  A5. Groundwater                      :   7.0 / 15
----------------------------------------------------------------
  Basic RMR (A1+A2+A3+A4+A5)           :  55.0
  Dry basic RMR (A1+A2+A3+A4+15)       :  63.0
  B. Orientation (slope, Fair): -25
  FINAL RMR89                          :  30.0 / 100
  MRMR-style adjustment (approximate): 41.9
  True Laubscher MRMR uses Laubscher's own rating system.
----------------------------------------------------------------
  Empirical correlations and ranges (basic RMR):
    Cohesion (c)       : 200-300 kPa  (~275 kPa)
    Friction Angle     : 25-35 deg  (~32.5 deg)
    Barton Q-Value Est : 3.39
    Hoek-Brown GSI Est : 58
    Deform. Modulus Em : 10.0 GPa
----------------------------------------------------------------
Civil tunnelling guidelines only; these are not mine support designs. They assume a 10 m horseshoe tunnel, drill and blast, and vertical stress below 25 MPa.
No guidance is available for this structure or span. Assess SMR and failure mechanisms for slopes.
----------------------------------------------------------------
Input record
Rating mode: discrete table
UCS: 85.0 MPa; RQD: 74.0%; spacing: 0.55 m
Joint ratings: persistence 2, aperture 4, roughness 5, infilling 4, weathering 3
Groundwater rating: 7 (Wet (10 - 25 L/min per 10 m)); structure: slope; orientation: Fair; span: 10.0 m
Adjustment factors: blasting 0.94, stress 1.0, weathering 0.9, orientation 0.9
UCS: supplied direct value
RQD: supplied direct value
Spacing: supplied direct value
Groundwater: general condition
Orientation: directly selected favourability
Persistence: 3 - 10 m (2)
Aperture: 0.1 - 1.0 mm (4)
Roughness: Rough (5)
Infilling: Hard filling < 5 mm (4)
Weathering: Moderately weathered (3)
================================================================"""
        self.assertEqual(rmr.format_report(p, rmr.calculate_rmr(p)), expected)



if __name__ == "__main__":
    unittest.main()
