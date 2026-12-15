"""Windows as the convergence words print them, for the web app's display of those words
(apps/web/src/lib/utils/__fixtures__/window-prints.json; proposal solver-limits.md §3 D6a).

    cd apps/api && uv run python -m tests.fixtures.window_prints \
        > ../web/src/lib/utils/__fixtures__/window-prints.json

``apps/web/scripts/gen-api-types.sh`` (``pnpm gen:types``) writes it with ``openapi.json``; it is
generated, never edited by hand, and ``tests/unit/test_window_prints_fixture.py`` fails while it
is stale. Each entry is a falling window's first value, its last value and the last's tolerance as
``status._window`` prints them for the words of a solve still converging
(``status._converging_words``): a flow change's in m³/s or an energy residual's in m, the same
prints either way. The web shows those words in display units (``utils/results.ts`` siText) and
must keep what the prints say: the first above the last, and the last above its tolerance or at
or below it as printed. The windows are seeded test inputs, chosen to reach every way the prints
are made:

- ``any``: a last value from 1e-14 to 1e3 and a first up to about 2.6 times it;
- ``steps``: a first a few floating-point steps above its last, where no print of 15 digits or
  fewer tells them apart and the words print their ``repr`` (``_exact_enough``);
- ``five``: a last value beside a four-figure print ending in a 5 (``_past_a_five``);
- ``round``: a first beside a decimal of one to three figures, which ``%g`` prints without the
  zeros that the window's common number of digits would give it ('1.2e-05' beside a last of
  '1.19999e-05': the first prints with fewer figures than the last);
- ``stop``: a last value beside a tolerance of one or two figures, above it or at or below it.

Each window's tolerance is below its last (``apart`` or not) or at or above it (within its stop),
a few floating-point steps away, a little or far, as ``_converging_words`` calls ``_window``.
"""

import json
import math
import random
from typing import Any

from opensolve_pipe.services.solver.status import _window

GENERATED_BY = "apps/api/tests/fixtures/window_prints.py"
SEED = 20261215
WINDOWS = 3000
FAMILIES = ("any", "steps", "five", "round", "stop")


def _steps(value: float, count: int, toward: float) -> float:
    for _ in range(count):
        value = math.nextafter(value, toward)
    return value


def _beside(rng: random.Random, value: float, *, above: bool) -> float:
    """A tolerance below ``value``, or at or above it (``above``): a few floating-point steps
    away, a little or far."""
    toward = math.inf if above else 0.0
    kind = rng.random()
    if kind < 0.3:
        if above and rng.random() < 0.3:
            return value
        return _steps(value, rng.randint(1, 4), toward)
    factor = 10.0 ** rng.uniform(-15.0, -0.5) if kind < 0.8 else rng.uniform(0.5, 0.99)
    beside = value * (1.0 + factor) if above else value * (1.0 - factor)
    if above:
        return max(beside, value)
    return beside if beside < value else math.nextafter(value, 0.0)


def _round(rng: random.Random, figures: int) -> float:
    """A decimal of ``figures`` significant figures, from 1e-14 to 1e3."""
    mantissa = rng.randrange(10 ** (figures - 1), 10**figures)
    return float(f"{mantissa}e{rng.randint(-14, 3) - figures + 1}")


def _window_values(rng: random.Random, family: str) -> tuple[float, float, float | None]:
    """A falling window's first and last value (first above last), and a tolerance where the
    family sets it."""
    if family == "steps":
        last = 10.0 ** rng.uniform(-14.0, 3.0)
        return _steps(last, rng.randint(1, 40), math.inf), last, None
    if family == "five":
        middle = (rng.randrange(100, 1000) * 10 + 5) * 10.0 ** rng.randint(-17, 0)
        last = middle * (1.0 + rng.choice((-1.0, 1.0)) * 10.0 ** rng.uniform(-16.0, -5.0))
    elif family == "round":
        near = _round(rng, rng.randint(1, 3))
        first = near if rng.random() < 0.3 else near * (1.0 + 10.0 ** rng.uniform(-16.0, -6.0))
        last = first * (1.0 - 10.0 ** rng.uniform(-15.0, -1.0))
        return first, min(last, math.nextafter(first, 0.0)), None
    elif family == "stop":
        stop = _round(rng, rng.randint(1, 2))
        within = rng.random() < 0.4
        sign = -1.0 if within else 1.0
        last = stop * (1.0 + sign * 10.0 ** rng.uniform(-15.0, -1.0))
        last = min(last, stop) if within else max(last, math.nextafter(stop, math.inf))
        first = last * (1.0 + 10.0 ** rng.uniform(-14.0, -0.2))
        return max(first, math.nextafter(last, math.inf)), last, stop
    else:
        last = 10.0 ** rng.uniform(-14.0, 3.0)
    first = last * (1.0 + 10.0 ** rng.uniform(-14.0, 0.2))
    return max(first, math.nextafter(last, math.inf)), last, None


def generate() -> dict[str, Any]:
    rng = random.Random(SEED)
    windows: list[list[str]] = []
    for index in range(WINDOWS):
        family = FAMILIES[index % len(FAMILIES)]
        first, last, stop = _window_values(rng, family)
        within = rng.random() < 0.35
        tolerance = stop if stop is not None else _beside(rng, last, above=within)
        # The words print the last apart from its tolerance where they say it would reach it
        # (an estimate, the last above its tolerance); not otherwise (``_converging_words``).
        apart = tolerance < last and rng.random() < 0.7
        assert first > last > 0.0
        assert tolerance > 0.0
        windows.append([*_window(first, last, tolerance, apart=apart)])
    return {"generatedBy": GENERATED_BY, "seed": SEED, "windows": windows}


def main() -> None:
    """The fixture as JSON, one window to a line."""
    data = generate()
    windows = ",\n".join(f"  {json.dumps(window)}" for window in data["windows"])
    head = f'"generatedBy": {json.dumps(data["generatedBy"])}, "seed": {data["seed"]}'
    print(f'{{\n {head},\n "windows": [\n{windows}\n ]\n}}')


if __name__ == "__main__":
    main()
