"""Tests for the upstream citation ingest_obc.py writes. Run: python -m unittest discover scripts"""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ingest_obc
import validate

REGISTRY = {"schema_version": 1, "boards": [
    {"name": "Test Board", "vid": 1, "pid": 2, "architecture": "arch", "vendor": "v", "ecosystem": "e", "transport": "usb"},
], "accessories": []}


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()


class UpstreamCitation(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "obc"
        (self.root / "registry").mkdir(parents=True)
        self.registry = self.root / "registry" / "registry.json"
        self.registry.write_text(json.dumps(REGISTRY), encoding="utf-8")
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "root")
        git(self.root, "add", ".")
        git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "registry")
        git(self.root, "remote", "add", "origin", "https://github.com/owner/Repo-Name.git")
        git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")

    def tearDown(self):
        self._tmp.cleanup()

    def test_cites_owner_name_commit_and_path_in_the_strict_repo_form(self):
        sha = git(self.root, "rev-parse", "HEAD")
        citation = ingest_obc.upstream_citation(self.registry)
        self.assertEqual(citation, f"repo:owner/Repo-Name@{sha}:registry/registry.json")
        self.assertTrue(validate.CITATION_FORMS["repo"].match(citation))

    def test_refuses_uncommitted_changes(self):
        self.registry.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ingest_obc.UpstreamNotCitable, "uncommitted changes"):
            ingest_obc.upstream_citation(self.registry)

    def test_refuses_a_commit_on_no_remote_branch(self):
        git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "local only")
        with self.assertRaisesRegex(ingest_obc.UpstreamNotCitable, "no remote branch"):
            ingest_obc.upstream_citation(self.registry)

    def test_refuses_a_file_outside_any_checkout(self):
        loose = Path(self._tmp.name) / "registry.json"
        loose.write_text("{}", encoding="utf-8")
        with self.assertRaises(ingest_obc.UpstreamNotCitable):
            ingest_obc.upstream_citation(loose)


class WriteEntry(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "t.json"

    def tearDown(self):
        self._tmp.cleanup()

    def entry(self, citation, retrieved="2026-11-06", vid=1):
        return {"schema_version": 0, "id": "boards/t", "namespace": "boards", "name": "t", "description": "t",
                "source": {"citation": citation, "retrieved": retrieved, "upstream_schema_version": 1},
                "attributes": {"usb_ids": [{"vid": vid, "pid": 2}]}, "links": {}}

    def test_unchanged_facts_keep_the_commit_they_were_read_from(self):
        old = "repo:o/r@" + "a" * 40 + ":registry/registry.json"
        self.assertTrue(ingest_obc.write_entry(self.path, self.entry(old)))
        new = "repo:o/r@" + "b" * 40 + ":registry/registry.json"
        self.assertFalse(ingest_obc.write_entry(self.path, self.entry(new, retrieved="2026-11-07")))
        self.assertEqual(json.loads(self.path.read_text())["source"], {"citation": old, "retrieved": "2026-11-06", "upstream_schema_version": 1})

    def test_changed_facts_move_to_the_new_commit_and_date(self):
        old = "repo:o/r@" + "a" * 40 + ":registry/registry.json"
        ingest_obc.write_entry(self.path, self.entry(old))
        new = "repo:o/r@" + "b" * 40 + ":registry/registry.json"
        self.assertTrue(ingest_obc.write_entry(self.path, self.entry(new, retrieved="2026-11-07", vid=9)))
        self.assertEqual(json.loads(self.path.read_text())["source"]["citation"], new)
        self.assertEqual(json.loads(self.path.read_text())["source"]["retrieved"], "2026-11-07")

    def test_a_free_text_citation_is_replaced_and_dated_even_when_facts_are_unchanged(self):
        ingest_obc.write_entry(self.path, self.entry("Oh-Ben-Claw registry/registry.json (generated)"))
        new = "repo:o/r@" + "b" * 40 + ":registry/registry.json"
        self.assertTrue(ingest_obc.write_entry(self.path, self.entry(new, retrieved="2026-11-07")))
        # The facts were re-read from the cited commit on the new date; the old date belonged to a citation that is gone.
        self.assertEqual(json.loads(self.path.read_text())["source"], {"citation": new, "retrieved": "2026-11-07", "upstream_schema_version": 1})

    def test_a_reingest_keeps_a_module_record_a_module_record(self):
        """Upstream has no pins. A re-ingest that dropped the module block, or put the
        version back to 0 under it, would undo ADR-0010 for that record without a word."""
        cite = "repo:o/r@" + "a" * 40 + ":registry/registry.json"
        raised = dict(self.entry(cite), schema_version=1, part_kind="module",
                      module={"placeholder": "describes no real part"})
        self.path.write_text(json.dumps(raised, indent=2) + "\n", encoding="utf-8")

        self.assertFalse(ingest_obc.write_entry(self.path, self.entry(cite, retrieved="2026-11-07")))
        self.assertEqual(json.loads(self.path.read_text()), raised)

        self.assertTrue(ingest_obc.write_entry(self.path, self.entry(cite, retrieved="2026-11-07", vid=9)))
        after = json.loads(self.path.read_text())
        self.assertEqual(after["schema_version"], 1)
        self.assertEqual(after["part_kind"], "module")
        self.assertEqual(after["module"], raised["module"])
        self.assertEqual(after["attributes"]["usb_ids"][0]["vid"], 9)

    def test_a_reingest_keeps_a_version_it_does_not_know(self):
        """A wrong version is the validator's to report. Rewriting it to 0 under a
        module block replaced that report with a different one."""
        cite = "repo:o/r@" + "a" * 40 + ":registry/registry.json"
        for odd in (True, "1", 1.0, 99):
            with self.subTest(odd=odd):
                raised = dict(self.entry(cite), schema_version=odd, part_kind="module",
                              module={"placeholder": "describes no real part"})
                self.path.write_text(json.dumps(raised, indent=2) + "\n", encoding="utf-8")
                ingest_obc.write_entry(self.path, self.entry(cite, vid=9))
                after = json.loads(self.path.read_text())
                self.assertEqual(after["schema_version"], odd)
                self.assertIs(type(after["schema_version"]), type(odd))
                self.assertEqual(after["module"], raised["module"])

    def test_a_reingest_keeps_the_arduino_ids_and_version_2(self):
        """The ids come from a core's board list, not from registry.json (ADR-0011).
        An empty block is wrong, and is the validator's to report."""
        cite = "repo:o/r@" + "a" * 40 + ":registry/registry.json"
        for block in ({"placeholder": "describes no real board"}, {}):
            with self.subTest(block=block):
                raised = dict(self.entry(cite), schema_version=2, arduino=block)
                self.path.write_text(json.dumps(raised, indent=2) + "\n", encoding="utf-8")
                ingest_obc.write_entry(self.path, self.entry(cite, vid=9))
                after = json.loads(self.path.read_text())
                self.assertEqual(after["arduino"], block)
                self.assertEqual(after["schema_version"], 2)
                self.assertEqual(after["attributes"]["usb_ids"][0]["vid"], 9)

    def test_a_reingest_keeps_the_pin_list_and_version_3(self):
        """The pads come from the maker's pin table, not from registry.json (ADR-0012).
        An empty block is wrong, and is the validator's to report."""
        cite = "repo:o/r@" + "a" * 40 + ":registry/registry.json"
        for block in ({"placeholder": "describes no real board"}, {}):
            with self.subTest(block=block):
                raised = dict(self.entry(cite), schema_version=3, pinout=block)
                self.path.write_text(json.dumps(raised, indent=2) + "\n", encoding="utf-8")
                ingest_obc.write_entry(self.path, self.entry(cite, vid=9))
                after = json.loads(self.path.read_text())
                self.assertEqual(after["pinout"], block)
                self.assertEqual(after["schema_version"], 3)
                self.assertEqual(after["attributes"]["usb_ids"][0]["vid"], 9)

    def test_a_reingest_keeps_an_empty_module_block(self):
        """`module: {}` is invalid, and says so. Dropping it and keeping part_kind
        made the validator report a missing block that was never missing."""
        cite = "repo:o/r@" + "a" * 40 + ":registry/registry.json"
        raised = dict(self.entry(cite), schema_version=1, part_kind="module", module={})
        self.path.write_text(json.dumps(raised, indent=2) + "\n", encoding="utf-8")
        ingest_obc.write_entry(self.path, self.entry(cite, vid=9))
        after = json.loads(self.path.read_text())
        self.assertEqual(after["module"], {})
        self.assertEqual(after["part_kind"], "module")
        self.assertEqual(after["schema_version"], 1)

    def test_a_reingest_does_not_raise_a_version_0_file(self):
        cite = "repo:o/r@" + "a" * 40 + ":registry/registry.json"
        ingest_obc.write_entry(self.path, self.entry(cite))
        ingest_obc.write_entry(self.path, self.entry(cite, vid=9))
        self.assertEqual(json.loads(self.path.read_text())["schema_version"], 0)


if __name__ == "__main__":
    unittest.main()
