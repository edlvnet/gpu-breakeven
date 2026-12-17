"""The citation rule: every default carries source, url, date_checked and status,
and the loader refuses to hand out numbers from a file that breaks it.
"""

import tempfile
import textwrap
import unittest
from pathlib import Path

from gpu_breakeven.assumptions import (
    REQUIRED_FIELDS,
    STATUSES,
    AssumptionError,
    Assumptions,
)
from tests.support import load

MINIMAL = """\
[meta]
schema = 1

[thing.entry]
value = 1.0
unit = "each"
source = "a real source"
url = "https://example.com/prices"
date_checked = "2026-12-17"
status = "verified"
"""


def write(tmp: Path, text: str, name: str = "assumptions.toml") -> Path:
    path = tmp / name
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


class TestLiveFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = load()

    def test_schema_is_one(self):
        self.assertEqual(self.a.meta["schema"], 1)

    def test_has_at_least_sixty_entries(self):
        self.assertGreaterEqual(len(self.a), 60, "the model's inputs should all be cited here")

    def test_every_entry_has_all_required_fields(self):
        for entry in self.a:
            for name in REQUIRED_FIELDS:
                value = getattr(entry, name)
                self.assertTrue(value is not None and value != "", f"{entry.key}.{name} is empty")

    def test_every_status_is_known(self):
        for entry in self.a:
            self.assertIn(entry.status, STATUSES, entry.key)

    def test_every_date_parses(self):
        for entry in self.a:
            entry.checked_on  # raises if malformed

    def test_every_url_is_external_or_local(self):
        for entry in self.a:
            self.assertTrue(
                entry.is_external or entry.url.startswith("local:"), f"{entry.key}: {entry.url}"
            )

    def test_local_anchors_resolve(self):
        local = [e for e in self.a if e.url.startswith("local:")]
        self.assertGreaterEqual(len(local), 4)
        for entry in local:
            self.assertFalse(entry.url.endswith("#"), entry.key)

    def test_assumed_entries_carry_a_rationale(self):
        for entry in self.a:
            if entry.status == "assumed":
                self.assertTrue(entry.note, f"{entry.key} is assumed but has no note")

    def test_values_are_numbers_text_or_number_lists(self):
        for entry in self.a:
            self.assertIsInstance(entry.value, (int, float, str, list), entry.key)

    def test_published_targets_carry_a_tolerance(self):
        for entry in self.a:
            if entry.key.startswith(("published.", "post06.")):
                self.assertIsNotNone(entry.tolerance, entry.key)

    def test_published_targets_point_at_a_post_or_the_ledger(self):
        for entry in self.a:
            if entry.key.startswith(("published.", "post06.")):
                self.assertTrue(
                    "blulama.com" in entry.url or entry.url.startswith("local:"),
                    f"{entry.key}: {entry.url}",
                )

    def test_by_status_covers_every_entry(self):
        grouped = self.a.by_status()
        self.assertEqual(sum(len(v) for v in grouped.values()), len(self.a))

    def test_no_duplicate_keys(self):
        keys = self.a.keys()
        self.assertEqual(len(keys), len(set(keys)))

    def test_unknown_key_raises(self):
        with self.assertRaises(AssumptionError):
            self.a.number("no.such.key")

    def test_number_rejects_a_list(self):
        with self.assertRaises(AssumptionError):
            self.a.number("facility.colo_rent_rungs")

    def test_numbers_reads_a_list(self):
        self.assertEqual(self.a.numbers("facility.colo_rent_rungs"), [150.0, 200.0, 250.0])


class TestDrift(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = load()
        cls.median = cls.a.entry("market.h100_on_demand.market_median")

    def test_the_drifted_input_is_recorded(self):
        self.assertEqual(self.median.key, "market.h100_on_demand.market_median")
        self.assertTrue(self.median.has_drift)

    def test_history_has_three_readings(self):
        self.assertEqual(len(self.median.history), 3)

    def test_history_is_in_date_order(self):
        dates = [d.date for d in self.median.history]
        self.assertEqual(dates, sorted(dates))

    def test_default_is_still_the_published_value(self):
        self.assertAlmostEqual(self.median.value, 3.72)
        self.assertAlmostEqual(self.median.history[0].value, 3.72)

    def test_history_shows_the_later_readings_moved(self):
        values = [d.value for d in self.median.history]
        self.assertEqual(values, [3.72, 3.59, 3.66])
        self.assertTrue(self.median.moved_since_default())

    def test_drift_is_not_adopted_silently(self):
        self.assertIn("DRIFT RECORDED", self.median.note)

    def test_every_history_row_is_fully_cited(self):
        for d in self.median.history:
            self.assertTrue(d.source)
            self.assertTrue(d.url.startswith("http"))

    def test_drifted_lists_it(self):
        self.assertIn(self.median.key, [e.key for e in self.a.drifted()])


class TestLoaderRefusesBadCitations(unittest.TestCase):
    def assertLoadFails(self, text: str, needle: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write(Path(tmp), text)
            with self.assertRaises(AssumptionError) as caught:
                Assumptions.load(path)
            self.assertIn(needle, str(caught.exception))

    def test_missing_source(self):
        text = MINIMAL.replace('source = "a real source"\n', "")
        self.assertLoadFails(text, "missing source")

    def test_missing_url(self):
        text = MINIMAL.replace('url = "https://example.com/prices"\n', "")
        self.assertLoadFails(text, "missing url")

    def test_missing_date_checked(self):
        text = MINIMAL.replace('date_checked = "2026-12-17"\n', "")
        self.assertLoadFails(text, "missing date_checked")

    def test_missing_status(self):
        text = MINIMAL.replace('status = "verified"\n', "")
        self.assertLoadFails(text, "missing status")

    def test_missing_unit(self):
        text = MINIMAL.replace('unit = "each"\n', "")
        self.assertLoadFails(text, "missing unit")

    def test_empty_source_is_rejected(self):
        self.assertLoadFails(MINIMAL.replace('"a real source"', '""'), "source")

    def test_unknown_status_is_rejected(self):
        self.assertLoadFails(MINIMAL.replace('"verified"', '"probably"'), "status")

    def test_bad_date_is_rejected(self):
        self.assertLoadFails(MINIMAL.replace("2026-12-17", "17/12/2026"), "date_checked")

    def test_impossible_date_is_rejected(self):
        self.assertLoadFails(MINIMAL.replace("2026-12-17", "2026-02-31"), "not a real date")

    def test_relative_url_is_rejected(self):
        self.assertLoadFails(
            MINIMAL.replace("https://example.com/prices", "./prices.csv"), "neither http(s)"
        )

    def test_bare_scalar_leaf_is_rejected(self):
        text = MINIMAL + "\n[thing.uncited]\nvalue = 42\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = write(Path(tmp), text)
            with self.assertRaises(AssumptionError) as caught:
                Assumptions.load(path)
            self.assertIn("missing", str(caught.exception))

    def test_scalar_outside_a_table_is_rejected(self):
        text = MINIMAL + "\n[loose_table]\nanswer = 42\n"
        self.assertLoadFails(text, "bare value")

    def test_assumed_without_a_note_is_rejected(self):
        self.assertLoadFails(MINIMAL.replace('"verified"', '"assumed"'), "needs a note")

    def test_local_url_to_a_missing_file_is_rejected(self):
        self.assertLoadFails(
            MINIMAL.replace("https://example.com/prices", "local:MISSING.md#nowhere"), "missing file"
        )

    def test_local_url_to_a_missing_anchor_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "NOTES.md").write_text("# Notes\n\n## Present heading\n", encoding="utf-8")
            text = MINIMAL.replace(
                "https://example.com/prices", "local:NOTES.md#absent-heading"
            )
            path = write(Path(tmp), text)
            with self.assertRaises(AssumptionError) as caught:
                Assumptions.load(path)
            self.assertIn("absent-heading", str(caught.exception))

    def test_local_url_to_a_present_anchor_is_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "NOTES.md").write_text("# Notes\n\n## Present heading\n", encoding="utf-8")
            text = MINIMAL.replace(
                "https://example.com/prices", "local:NOTES.md#present-heading"
            )
            path = write(Path(tmp), text)
            loaded = Assumptions.load(path)
            self.assertEqual(len(loaded), 1)

    def test_missing_schema_is_rejected(self):
        self.assertLoadFails(MINIMAL.replace("schema = 1\n", ""), "schema")

    def test_wrong_schema_is_rejected(self):
        self.assertLoadFails(MINIMAL.replace("schema = 1", "schema = 7"), "unsupported schema")

    def test_empty_file_is_rejected(self):
        self.assertLoadFails("[meta]\nschema = 1\n", "no cited assumptions")

    def test_error_names_the_offending_key(self):
        text = MINIMAL.replace('source = "a real source"\n', "")
        with tempfile.TemporaryDirectory() as tmp:
            path = write(Path(tmp), text)
            with self.assertRaises(AssumptionError) as caught:
                Assumptions.load(path)
            self.assertIn("thing.entry", str(caught.exception))

    def test_missing_file_is_reported(self):
        with self.assertRaises(AssumptionError):
            Assumptions.load(Path("/nonexistent/assumptions.toml"))


class TestWithValue(unittest.TestCase):
    def test_replacement_does_not_mutate_the_original(self):
        a = load()
        changed = a.with_value("published.mult.aws", 3.00)
        self.assertAlmostEqual(a.number("published.mult.aws"), 2.70)
        self.assertAlmostEqual(changed.number("published.mult.aws"), 3.00)

    def test_replacement_keeps_the_citation(self):
        a = load()
        changed = a.with_value("published.mult.aws", 3.00)
        entry = changed.entry("published.mult.aws")
        self.assertTrue(entry.source)
        self.assertTrue(entry.url)
        self.assertEqual(entry.status, "published")


if __name__ == "__main__":
    unittest.main()
