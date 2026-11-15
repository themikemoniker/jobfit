"""Tests for jobfit.memory: SeenStore persistence and fuzzy matching."""

from __future__ import annotations

import pytest

from jobfit.memory import SeenEntry, SeenStore


def make_entry(**overrides) -> SeenEntry:
    defaults = {
        "company": "Meridian GmbH",
        "role": "Senior Python Engineer",
        "url": "https://example.com/jobs/1",
        "date": "2026-03-14",
        "score": 85,
        "output_dir": ".jobfit/out/acme-senior-python-engineer",
    }
    defaults.update(overrides)
    return SeenEntry(**defaults)


class TestSeenStorePersistence:
    def test_missing_file_starts_empty(self, tmp_path):
        store = SeenStore(tmp_path / "memory.json")
        assert store.all() == []

    def test_record_persists_across_instances(self, tmp_path):
        path = tmp_path / "memory.json"
        SeenStore(path).record(make_entry())

        reloaded = SeenStore(path)
        entries = reloaded.all()
        assert len(entries) == 1
        assert entries[0].company == "Meridian GmbH"
        assert entries[0].role == "Senior Python Engineer"
        assert entries[0].score == 85
        assert entries[0].url == "https://example.com/jobs/1"

    def test_corrupt_json_raises_value_error(self, tmp_path):
        path = tmp_path / "memory.json"
        path.write_text("{not json", encoding="utf-8")
        with pytest.raises(ValueError):
            SeenStore(path)

    def test_wrong_shape_raises_value_error(self, tmp_path):
        path = tmp_path / "memory.json"
        path.write_text('{"other": []}', encoding="utf-8")
        with pytest.raises(ValueError):
            SeenStore(path)


class TestFindMatch:
    def test_exact_match(self, tmp_path):
        store = SeenStore(tmp_path / "memory.json")
        store.record(make_entry())
        assert store.find_match("Meridian GmbH", "Senior Python Engineer") is not None

    def test_fuzzy_match_hits_reworded_role(self, tmp_path):
        store = SeenStore(tmp_path / "memory.json")
        store.record(make_entry())
        # Reworded but recognizably the same role.
        hit = store.find_match("Meridian GmbH", "Senior Python Developer")
        assert hit is not None
        assert hit.url == "https://example.com/jobs/1"

    def test_word_reorder_matches(self, tmp_path):
        store = SeenStore(tmp_path / "memory.json")
        store.record(make_entry(role="Widget Operations Analyst"))
        assert store.find_match("Meridian GmbH", "Analyst, Widget Operations") is not None

    def test_one_word_apart_titles_are_different_jobs(self, tmp_path):
        # Character similarity is 0.81 here, yet these are different roles on one team.
        store = SeenStore(tmp_path / "memory.json")
        store.record(make_entry(company="Spotify", role="Senior Data Engineer - Data Platform"))
        assert store.find_match("Spotify", "Backend Engineer - Data Platform") is None
        assert store.find_match("Spotify", "Engineering Manager - Data Platform") is None

    def test_seniority_change_is_a_different_job(self, tmp_path):
        store = SeenStore(tmp_path / "memory.json")
        store.record(make_entry(role="Senior Python Engineer"))
        assert store.find_match("Meridian GmbH", "Python Engineer") is None

    def test_punctuation_and_typo_variants_match(self, tmp_path):
        store = SeenStore(tmp_path / "memory.json")
        store.record(make_entry(role="Senior Python Engineer"))
        assert store.find_match("Meridian GmbH", "Senior Python Engineer (m/f/d)") is not None
        assert store.find_match("Meridian GmbH", "Senior Pyhton Engineer") is not None

    def test_no_match_on_different_role(self, tmp_path):
        store = SeenStore(tmp_path / "memory.json")
        store.record(make_entry())
        assert store.find_match("Meridian GmbH", "Head of Sales") is None

    def test_no_match_on_different_company(self, tmp_path):
        store = SeenStore(tmp_path / "memory.json")
        store.record(make_entry())
        assert store.find_match("Tallow Corp", "Senior Python Engineer") is None


class TestCompanyNormalization:
    def test_suffix_variants_match(self, tmp_path):
        store = SeenStore(tmp_path / "memory.json")
        store.record(make_entry(company="Meridian GmbH"))
        # Same company, different legal suffix and casing.
        assert store.find_match("MERIDIAN AG", "Senior Python Engineer") is not None

    def test_suffix_stripped_casefolded(self, tmp_path):
        store = SeenStore(tmp_path / "memory.json")
        store.record(make_entry(company="Juniper Cobalt ApS", role="Head of Sales"))
        # Company matches after suffix/case normalization...
        assert store.find_match("JUNIPER COBALT", "Head of Sales") is not None
        # ...but a different role never matches.
        assert store.find_match("Juniper Cobalt Ltd", "Research Lead") is None

    def test_suffix_only_difference_matches_despite_role(self, tmp_path):
        store = SeenStore(tmp_path / "memory.json")
        store.record(make_entry(company="Quarry Ltd", role="Data Scientist"))
        assert store.find_match("Quarry Inc", "Data Scientist") is not None

    def test_distinct_names_still_differ(self, tmp_path):
        store = SeenStore(tmp_path / "memory.json")
        store.record(make_entry(company="Meridian GmbH"))
        assert store.find_match("Harbor Industries", "Senior Python Engineer") is None


def test_record_skips_the_same_posting_twice(tmp_path):
    # A --keep-seen rerun tailors the same postings again; memory must not pile up.
    store = SeenStore(tmp_path / "memory.json")
    store.record(make_entry())
    store.record(make_entry(score=40))
    assert len(store.all()) == 1


def test_record_keeps_distinct_postings_with_the_same_title(tmp_path):
    # Companies often post one title for several teams; each posting is its own recommendation.
    store = SeenStore(tmp_path / "memory.json")
    store.record(make_entry(url="https://example.com/jobs/1"))
    store.record(make_entry(url="https://example.com/jobs/2"))
    assert [e.url for e in store.all()] == ["https://example.com/jobs/1", "https://example.com/jobs/2"]


def test_record_without_url_dedupes_on_company_and_title(tmp_path):
    store = SeenStore(tmp_path / "memory.json")
    store.record(make_entry(url=""))
    store.record(make_entry(company="MERIDIAN AG", role="senior python engineer", url=""))
    assert len(store.all()) == 1
