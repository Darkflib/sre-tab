"""``sre-tab generate-vapid-key``: the key, alone, on stdout."""

from __future__ import annotations

import pytest

from app.cli import main
from app.push import vapid


def test_stdout_is_exactly_one_usable_key(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["generate-vapid-key"]) == 0
    out, err = capsys.readouterr()

    # Nothing but the key and its newline, so piping it into a secret
    # store stores the key and not a label.
    assert out.count("\n") == 1
    key = out.strip()
    loaded = vapid.load(key)
    assert vapid.public_key(loaded) in err
    assert key not in err


def test_each_run_is_a_new_key(capsys: pytest.CaptureFixture[str]) -> None:
    main(["generate-vapid-key"])
    first = capsys.readouterr().out
    main(["generate-vapid-key"])
    assert capsys.readouterr().out != first
