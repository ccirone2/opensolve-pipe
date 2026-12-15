"""The web app's window fixture (apps/web/src/lib/utils/__fixtures__/window-prints.json) is what
``tests/fixtures/window_prints.py`` generates now with the real ``status._window``, so the web's
display of the convergence words (``utils/results.ts`` siText) is checked against the prints the
API makes (proposal solver-limits.md §3 D6a); and it holds every way those prints are made."""

import json
from decimal import Decimal
from pathlib import Path

from tests.fixtures.window_prints import generate

WEB_FIXTURE = (
    Path(__file__).parents[3] / "web" / "src" / "lib" / "utils" / "__fixtures__"
) / "window-prints.json"


def _figures(shown: str) -> int:
    """Significant figures of a print, as written (``%g`` and ``repr`` write no trailing zero
    after a decimal point)."""
    return len("".join(map(str, Decimal(shown).normalize().as_tuple().digits)))


def test_the_fixture_holds_every_way_a_window_prints() -> None:
    windows = generate()["windows"]
    assert len(windows) == 3000
    first_fewer = above = at_or_below = equal = long = 0
    for first, last, tolerance in windows:
        assert Decimal(first) > Decimal(last) > 0  # a fall, as printed
        assert Decimal(tolerance) > 0
        above += Decimal(last) > Decimal(tolerance)
        at_or_below += Decimal(last) <= Decimal(tolerance)
        equal += last == tolerance
        # A first value printed with fewer figures than its last ('1.2e-05' beside '1.19999e-05':
        # %g leaves out the zeros the window's number of digits gives it).
        first_fewer += _figures(first) < _figures(last)
        long += max(map(_figures, (first, last, tolerance))) > 15  # the repr fallback
    assert min(above, at_or_below, equal, first_fewer, long) >= 100, (
        above,
        at_or_below,
        equal,
        first_fewer,
        long,
    )


def test_the_web_fixture_is_current() -> None:
    assert WEB_FIXTURE.exists(), (
        f"{WEB_FIXTURE} is missing: run `pnpm gen:types` in apps/web (scripts/gen-api-types.sh "
        "writes it: cd ../api && uv run --quiet python -m tests.fixtures.window_prints)"
    )
    web = json.loads(WEB_FIXTURE.read_text(encoding="utf-8"))
    assert web == generate(), f"{WEB_FIXTURE} is out of date: run `pnpm gen:types` in apps/web"
