"""Bundled sample data and a helper to locate it after install."""

from __future__ import annotations

from importlib.resources import files


def sample_tape_path() -> str:
    """
    Absolute filesystem path to the bundled sample news tape. Works after a
    `pip install` from GitHub — the file ships inside the package, so students
    don't need a copy in their notebook's working directory.

        import news_trading as nt
        nt.run_backtest(nt.sample_tape_path())
    """
    return str(files("news_trading.data").joinpath("sample_tape.jsonl"))
