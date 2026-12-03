"""Shared test setup: no test ever touches the real data directory (task 2.7).

Every test gets a fresh temp data directory through HFC_DATA_DIR, so session and note stores, and the
startup note purge, only ever open files under pytest's temp area. tests/run_fast.py already does this for
the whole run; this covers running pytest directly too.
"""
import pytest


@pytest.fixture(autouse=True)
def _temp_data_dir(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("HFC_DATA_DIR", str(tmp_path_factory.mktemp("hfc-data")))
