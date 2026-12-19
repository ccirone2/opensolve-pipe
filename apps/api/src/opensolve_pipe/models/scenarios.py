"""Scenarios: named sets of overrides of base-project values (PRD §3.8, SDD §4.12, CLAUDE.md D15,
docs/proposals/scenario-manager.md).

A scenario changes values only, never topology. Each override names a target in the base
project (a component, one pipe of a connection, or the project itself) and one field the
allow-list names for that target's type. Its value is checked against the target's own field and
validators when the scenario is applied (services/scenarios.py). A scenario overrides each value
at most once, so the order of its overrides does not change the result.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Discriminator, Field, JsonValue, Tag, model_validator
from pydantic.alias_generators import to_camel
from pydantic.config import JsonDict

from .base import CamelModel, Identifier, Name, OutputModel
from .components import (
    Api526Orifice,
    AssignedFlow,
    BaseComponent,
    CertifiedOrifice,
    CheckValve,
    ControlValve,
    EffectiveOrifice,
    Equipment,
    IdealReferenceNode,
    IsolationValve,
    Orifice,
    Plug,
    Pump,
    PumpControl,
    RatedFlowCoefficient,
    RatedPoint,
    ReliefValve,
    Reservoir,
    TeeBranch,
    WyeBranch,
)
from .fluids import BuiltinFluid
from .piping import MAX_PIPES, SPEC_FIELDS

MAX_SCENARIOS = 20
"""Scenarios per project: 20 of MAX_OVERRIDES fit the 1 MB body limit with the largest project
(proposal §2.5)."""
MAX_OVERRIDES = 30
"""Overrides per scenario (proposal §2.5)."""
MAX_DESCRIPTION = 500
"""Characters of a scenario's description."""

ComponentField = Literal[
    "status",
    "speed",
    "control.setpoint",
    "setpoint",
    "resistance",
    "liquidLevel",
    "surfacePressure",
    "pressure",
    "flow",
    "rating",
    "rating.pressureLoss",
    "rating.flow",
    "rating.density",
    "rating.value",
    "boreDiameter",
    "dischargeCoefficient",
    "setPressure",
    "capacity",
    "capacity.letter",
    "capacity.area",
    "capacity.dischargeCoefficient",
    "capacity.overpressure",
]
"""Overridable values of components; each component type takes the ones x-override-fields
lists for it."""
PipeField = Literal["spec", "length"]
"""Overridable values of one pipe: its spec (material, schedule, nominal size and the bore and
roughness overrides, or a pipe spec of the project library, replaced together) and its
length."""
ProjectField = Literal["fluid", "fluid.temperature"]
"""Overridable values of the project: the whole fluid, or a built-in fluid's temperature."""
PipeSpecField = Literal["innerDiameter", "roughness"]
"""Overridable values of a project library pipe spec (CLAUDE.md D22): its inner diameter, and
its roughness (null: the material's cited roughness at the spec's bore). Every pipe segment that
refers to the spec takes the case's value."""
ResistanceEntryField = Literal["value", "coefficient"]
"""Overridable values of a project library resistance entry (CLAUDE.md D22): its value, in the
entry's own kind, or the whole coefficient (kind, value and a K's reference diameter, replaced
together). Every valve and fitting that refers to the entry takes the case's value."""


# --------------------------------------------------------------------------- the allow-list


@dataclass(frozen=True)
class Overridable:
    """One value a scenario may override on a target type (the allow-list, proposal §2.2)."""

    path: tuple[str, ...]
    """snake_case attributes from the target to the value (empty for a group)."""
    holder: type[BaseModel] | None = None
    """The model that must hold the value's last attribute; None: the target itself. A value
    whose holder is missing in the base project (a fixed-speed pump's control) is not
    applicable. Its schema bounds the value (x-override-fields' ``schema``)."""
    keys: tuple[str, ...] = ()
    """A group: these sibling attributes of the holder are replaced together."""
    unit: str | Callable[[Any], str] = ""
    """Trace unit of the value ('m', 'Pa(g)', 'Pa (difference)', 'm³/s', 'kg/m³', 'K', '' for
    none; never a bare 'Pa', SDD §4.10), or a function of the target giving it."""
    label: str | Callable[[Any], str] = ""
    """Name of the value in notes and the methods summary, or a function of the target (None
    where there is none: an orphaned override) giving it."""
    also_held_by: tuple[type[BaseModel], ...] = ()
    """Other models that hold the same value with the same bounds: members of a union told apart
    by kind that each hold it (a relief valve's capacity.area, an effective or a certified area,
    proposal pressure-relief-valve.md decision 18). The holder test admits each of ``holders``;
    the bounds are ``holder``'s (a unit test pins them equal)."""

    @property
    def holders(self) -> tuple[type[BaseModel], ...]:
        """Every model that may hold the value (empty: the target itself)."""
        return (self.holder, *self.also_held_by) if self.holder is not None else ()


def _setpoint_unit(valve: Any) -> str:
    """A control valve's setpoint is a flow (FCV) or a gauge pressure (PRV, PSV)."""
    return "m³/s" if getattr(valve, "valve_type", None) == "fcv" else "Pa(g)"


def _speed_label(pump: Any) -> str:
    """A speed-controlled pump's speed is its maximum speed (D11), as its trace input says."""
    return "maximum speed ratio" if getattr(pump, "control", None) is not None else "speed ratio"


def _coefficient_label(equipment: Any) -> str:
    """An equipment item's rating.value is its Cv or Kv, by the kind its rating holds; with no
    target, or a target rated by a point, the plain name."""
    kind = getattr(getattr(equipment, "rating", None), "kind", None)
    return kind if kind in ("Cv", "Kv") else "flow coefficient"


def _capacity_area_label(relief: Any) -> str:
    """A relief valve's capacity.area is an effective area or a certified (actual) area, by the
    kind its capacity holds; with no target, or a letter, the plain name."""
    kind = getattr(getattr(relief, "capacity", None), "kind", None)
    if kind == "effective":
        return "API 520 effective area"
    if kind == "certified":
        return "actual orifice area"
    return "orifice area"


def _entry_value_label(entry: Any) -> str:
    """A resistance entry's value is a K, a Cv or a Kv, by the entry's kind; with no target, the
    plain name."""
    kind = getattr(entry, "kind", None)
    return str(kind) if kind in ("K", "Cv", "Kv") else "coefficient value"


def override_unit(entry: Overridable, target: BaseModel) -> str:
    """The trace unit of ``entry``'s value on ``target``."""
    return entry.unit(target) if callable(entry.unit) else entry.unit


def override_label(entry: Overridable, target: BaseModel | None = None) -> str:
    """The name of ``entry``'s value on ``target`` (None: no target, the plain name)."""
    return entry.label(target) if callable(entry.label) else entry.label


_STATUS = Overridable(("status",), label="status")
_RESISTANCE = Overridable(("resistance",), label="resistance")

COMPONENT_FIELDS: dict[type[BaseComponent], dict[str, Overridable]] = {
    Reservoir: {
        "liquidLevel": Overridable(("liquid_level",), unit="m", label="liquid level"),
        "surfacePressure": Overridable(
            ("surface_pressure",), unit="Pa(g)", label="surface pressure"
        ),
    },
    IdealReferenceNode: {"pressure": Overridable(("pressure",), unit="Pa(g)", label="pressure")},
    Plug: {},
    AssignedFlow: {"flow": Overridable(("flow",), unit="m³/s", label="assigned flow")},
    TeeBranch: {},
    WyeBranch: {},
    Pump: {
        "status": _STATUS,
        "speed": Overridable(("speed",), label=_speed_label),
        "control.setpoint": Overridable(
            ("control", "setpoint"), holder=PumpControl, unit="m³/s", label="flow setpoint"
        ),
    },
    IsolationValve: {"status": _STATUS, "resistance": _RESISTANCE},
    CheckValve: {"status": _STATUS, "resistance": _RESISTANCE},
    ControlValve: {
        "status": _STATUS,
        "resistance": _RESISTANCE,
        "setpoint": Overridable(("setpoint",), unit=_setpoint_unit, label="setpoint"),
    },
    Equipment: {
        # The whole rating (another datasheet, of either kind), as "fluid" is the whole fluid,
        # and each of its values, held by the rating of its kind (a part the base element's
        # kind does not hold is not applicable).
        "rating": Overridable(("rating",), label="rating"),
        "rating.pressureLoss": Overridable(
            ("rating", "pressure_loss"),
            holder=RatedPoint,
            unit="Pa (difference)",
            label="rated pressure drop",
        ),
        "rating.flow": Overridable(
            ("rating", "flow"), holder=RatedPoint, unit="m³/s", label="rated flow"
        ),
        "rating.density": Overridable(
            ("rating", "density"), holder=RatedPoint, unit="kg/m³", label="rated fluid density"
        ),
        "rating.value": Overridable(
            ("rating", "value"), holder=RatedFlowCoefficient, label=_coefficient_label
        ),
    },
    Orifice: {
        # A second plate is one bore change, a calibrated plate one C; null sets ISO 5167-2's C
        # (the default), as a valve's resistance takes null for its default. The taps are
        # installation, the same in every case (proposal orifice-plate.md decision 20).
        "boreDiameter": Overridable(("bore_diameter",), unit="m", label="bore diameter"),
        "dischargeCoefficient": Overridable(
            ("discharge_coefficient",), label="discharge coefficient"
        ),
    },
    ReliefValve: {
        # The whole capacity (another valve, of any kind), as an equipment item's whole rating,
        # and each value, held by the capacity of its kind: a value the base valve's kind does
        # not hold is not applicable (proposal pressure-relief-valve.md decision 18). An
        # effective and a certified capacity each hold an area; a null overpressure sets ASME's
        # default.
        "status": _STATUS,
        "setPressure": Overridable(("set_pressure",), unit="Pa (difference)", label="set pressure"),
        "capacity": Overridable(("capacity",), label="capacity"),
        "capacity.letter": Overridable(
            ("capacity", "letter"), holder=Api526Orifice, label="API 526 orifice letter"
        ),
        "capacity.area": Overridable(
            ("capacity", "area"),
            holder=EffectiveOrifice,
            also_held_by=(CertifiedOrifice,),
            unit="m²",
            label=_capacity_area_label,
        ),
        "capacity.dischargeCoefficient": Overridable(
            ("capacity", "discharge_coefficient"),
            holder=CertifiedOrifice,
            label="rated coefficient of discharge",
        ),
        "capacity.overpressure": Overridable(
            ("capacity", "overpressure"),
            holder=CertifiedOrifice,
            label="overpressure at full lift",
        ),
    },
}
"""Overridable values by component type (every type of the Component union; {} for none)."""

PIPE_SPEC_KEYS = (*SPEC_FIELDS, "spec_id")
"""A pipe's spec: written as one value, so a scenario's pipe stays self-consistent (a material
change rewrites the schedule and size and drops the bore and roughness overrides; a specId, a
pipe spec of the project library, replaces them all, and a spec without one leaves it)."""

PIPE_FIELDS: dict[str, Overridable] = {
    "spec": Overridable((), keys=PIPE_SPEC_KEYS, label="spec"),
    "length": Overridable(("length",), unit="m", label="length"),
}
"""Overridable values of one pipe (PipeDefinition)."""

PROJECT_FIELDS: dict[str, Overridable] = {
    "fluid": Overridable(("fluid",), label="fluid"),
    "fluid.temperature": Overridable(
        ("fluid", "temperature"), holder=BuiltinFluid, unit="K", label="fluid temperature"
    ),
}
"""Overridable values of the project itself (the target; Project is not imported here, which
would be an import cycle)."""

RESISTANCE_COEFFICIENT_KEYS = ("kind", "value", "reference_diameter")
"""A resistance entry's coefficient: written as one value, so that a change of kind takes or
drops the reference diameter with it (a K is stated at a bore, a Cv or Kv at none)."""

PIPE_SPEC_ENTRY_FIELDS: dict[str, Overridable] = {
    "innerDiameter": Overridable(("inner_diameter",), unit="m", label="inner diameter"),
    "roughness": Overridable(("roughness",), unit="m", label="roughness"),
}
"""Overridable values of a project library pipe spec (PipeSpec): its name, source, material and
display values are base data, the same in every case."""

RESISTANCE_ENTRY_FIELDS: dict[str, Overridable] = {
    "value": Overridable(("value",), label=_entry_value_label),
    "coefficient": Overridable((), keys=RESISTANCE_COEFFICIENT_KEYS, label="coefficient"),
}
"""Overridable values of a project library resistance entry (ResistanceSpec): its name and
source are base data, the same in every case."""

LIBRARY_FIELDS: dict[str, dict[str, Overridable]] = {
    "pipeSpec": PIPE_SPEC_ENTRY_FIELDS,
    "resistanceEntry": RESISTANCE_ENTRY_FIELDS,
}
"""The allow-list of each project library override kind."""


def _published(entry: Overridable, target: str) -> JsonDict:
    schema = entry.holder.__name__ if entry.holder is not None else target
    if entry.keys:
        return {"schema": schema, "keys": [to_camel(k) for k in entry.keys]}
    published: JsonDict = {"schema": schema, "path": [to_camel(p) for p in entry.path]}
    if entry.also_held_by:
        published["holders"] = [cls.__name__ for cls in entry.holders]
    return published


def override_fields() -> JsonDict:
    """The allow-list as published in x-override-fields: by target schema, each field's holder
    schema and its camelCase path from the target (or the keys of a group), and, for a value
    several members of a union hold, every holder schema (``holders``)."""
    published: JsonDict = {
        cls.__name__: {name: _published(e, cls.__name__) for name, e in fields.items()}
        for cls, fields in COMPONENT_FIELDS.items()
    }
    published["PipeDefinition"] = {
        name: _published(e, "PipeDefinition") for name, e in PIPE_FIELDS.items()
    }
    published["Project"] = {name: _published(e, "Project") for name, e in PROJECT_FIELDS.items()}
    published["PipeSpec"] = {
        name: _published(e, "PipeSpec") for name, e in PIPE_SPEC_ENTRY_FIELDS.items()
    }
    published["ResistanceSpec"] = {
        name: _published(e, "ResistanceSpec") for name, e in RESISTANCE_ENTRY_FIELDS.items()
    }
    return published


def _scenario_schema_extra(schema: JsonDict) -> None:
    """Publish the allow-list as ``x-override-fields`` (the frontend's utils/model-rules.ts):
    by target schema (each component schema, PipeDefinition, Project, and the project library's
    PipeSpec and ResistanceSpec), the fields a scenario
    may override, with the schema that holds each value (its bounds are that schema's
    property) and its camelCase path from the target, or the keys of a group (a pipe's spec).
    A value that more than one member of a union holds (a relief valve's capacity.area, held by
    an effective and a certified capacity) also lists every holder schema in ``holders``, the
    first of them ``schema``; the value applies where the target holds any of them."""
    schema["x-override-fields"] = override_fields()


# --------------------------------------------------------------------------- overrides

_VALUE_DESCRIPTION = (
    "The value, SI, of the target field's own type (checked when the scenario is applied); "
    "the fields each target type takes: x-override-fields"
)


class ComponentOverride(CamelModel):
    """An override of one value of a component."""

    kind: Literal["component"]
    component_id: Identifier
    field: ComponentField = Field(
        description="camelCase path of the value relative to the component"
    )
    value: JsonValue = Field(description=_VALUE_DESCRIPTION)


class PipeOverride(CamelModel):
    """An override of one value of one pipe of a connection."""

    kind: Literal["pipe"]
    connection_id: Identifier
    pipe_index: int = Field(
        ge=0,
        le=MAX_PIPES - 1,
        description=(
            "0-based index into the connection's piping.pipes, as Fitting.pipeIndex (messages "
            "number pipes from 1)"
        ),
    )
    field: PipeField = Field(
        description=(
            "spec: an object with materialId and optionally schedule, nominalSize, "
            "innerDiameter and roughness, or with specId alone (a pipe spec of the project "
            "library), which replace all six; length: m"
        )
    )
    value: JsonValue = Field(description=_VALUE_DESCRIPTION)


class ProjectOverride(CamelModel):
    """An override of a project value: the whole fluid, or a built-in fluid's temperature."""

    kind: Literal["project"]
    field: ProjectField = Field(description="camelCase path of the value relative to the project")
    value: JsonValue = Field(description=_VALUE_DESCRIPTION)


class PipeSpecOverride(CamelModel):
    """An override of one value of a project library pipe spec (CLAUDE.md D22): every pipe
    segment that refers to the spec takes it in the case."""

    kind: Literal["pipeSpec"]
    spec_id: Identifier = Field(description="The id of a pipe spec of the project's pipeLibrary")
    field: PipeSpecField = Field(
        description="innerDiameter: m; roughness: m, or null for the material's cited roughness"
    )
    value: JsonValue = Field(description=_VALUE_DESCRIPTION)


class ResistanceEntryOverride(CamelModel):
    """An override of one value of a project library resistance entry (CLAUDE.md D22): every
    valve and fitting that refers to the entry takes it in the case."""

    kind: Literal["resistanceEntry"]
    resistance_id: Identifier = Field(
        description="The id of a resistance entry of the project's resistanceLibrary"
    )
    field: ResistanceEntryField = Field(
        description=(
            "value: the entry's K, Cv or Kv, in its own kind; coefficient: an object with kind "
            "and value, and referenceDiameter for a K, which replace all three"
        )
    )
    value: JsonValue = Field(description=_VALUE_DESCRIPTION)


OVERRIDE_KINDS = ("component", "pipe", "project", "pipeSpec", "resistanceEntry")
"""The tags of the override union."""


def _override_tag(value: object) -> str | None:
    kind = value.get("kind") if isinstance(value, dict) else getattr(value, "kind", None)
    return kind if kind in OVERRIDE_KINDS else None


Override = Annotated[
    Annotated[ComponentOverride, Tag("component")]
    | Annotated[PipeOverride, Tag("pipe")]
    | Annotated[ProjectOverride, Tag("project")]
    | Annotated[PipeSpecOverride, Tag("pipeSpec")]
    | Annotated[ResistanceEntryOverride, Tag("resistanceEntry")],
    Discriminator(
        # A callable discriminator, as FluidDefinition's, so that the error never quotes the
        # submitted tag (SDD §5.1.2).
        _override_tag,
        custom_error_type="invalid_override",
        custom_error_message=(
            "unknown override kind (expected 'component', 'pipe', 'project', 'pipeSpec' or "
            "'resistanceEntry')"
        ),
    ),
]

AnyOverride = (
    ComponentOverride | PipeOverride | ProjectOverride | PipeSpecOverride | ResistanceEntryOverride
)
"""Any override, as a plain union (for isinstance and annotations)."""


def override_target(override: AnyOverride) -> tuple[Any, ...]:
    """The target an override addresses: ('component', id), ('pipe', id, index), ('project',),
    ('pipeSpec', id) or ('resistanceEntry', id). A pipe spec and a resistance entry may share an
    id (each list is its own namespace, CLAUDE.md D22), so the kind is part of the target."""
    if isinstance(override, ComponentOverride):
        return ("component", override.component_id)
    if isinstance(override, PipeOverride):
        return ("pipe", override.connection_id, override.pipe_index)
    if isinstance(override, PipeSpecOverride):
        return ("pipeSpec", override.spec_id)
    if isinstance(override, ResistanceEntryOverride):
        return ("resistanceEntry", override.resistance_id)
    return ("project",)


def _parts(override: AnyOverride) -> set[str]:
    """The camelCase fields of a group override's keys (a resistance entry's coefficient:
    kind, value, referenceDiameter), whose single values are parts of it; empty otherwise."""
    if isinstance(override, ResistanceEntryOverride):
        entry = RESISTANCE_ENTRY_FIELDS[override.field]
        return {to_camel(k) for k in entry.keys}
    return set()


def overlap_problems(overrides: Sequence[AnyOverride]) -> list[str]:
    """Pairs of overrides that set one value twice, or a value and a part of it (fluid with
    fluid.temperature, a rating with rating.flow, a capacity with capacity.area, a resistance
    entry's coefficient with its value), by index only: request-validation errors never echo
    submitted values (SDD §5.1.2)."""
    problems: list[str] = []
    for j, later in enumerate(overrides):
        path_j = later.field.split(".")
        for i in range(j):
            earlier = overrides[i]
            if override_target(earlier) != override_target(later):
                continue
            path_i = earlier.field.split(".")
            if path_i == path_j:
                problems.append(f"overrides {i} and {j} set the same value")
            elif (
                path_i[: len(path_j)] == path_j
                or path_j[: len(path_i)] == path_i
                or later.field in _parts(earlier)
                or earlier.field in _parts(later)
            ):
                problems.append(
                    f"overrides {i} and {j} set a value and a part of it: set the part in the "
                    "whole value's override"
                )
    return problems


class Scenario(CamelModel):
    """A named case of the project: the base project with these values overridden. It changes
    values only, never components, connections, ports or pipe counts (PRD §3.8)."""

    model_config = ConfigDict(json_schema_extra=_scenario_schema_extra)

    id: Identifier = Field(description="Unique among the project's scenarios (its own namespace)")
    name: Name
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    overrides: list[Override] = Field(
        default_factory=list,
        max_length=MAX_OVERRIDES,
        description=(
            "At most one per value: no two set the same value of one target, nor a value and "
            "a part of it (fluid and fluid.temperature; an equipment item's rating and "
            "rating.flow; a relief valve's capacity and capacity.area; a resistance entry's "
            "coefficient and value)"
        ),
    )

    @model_validator(mode="after")
    def _check_overrides(self) -> Self:
        problems = overlap_problems(self.overrides)
        if problems:
            raise ValueError("; ".join(problems))
        return self


def duplicate_scenario_ids(scenarios: Sequence[Scenario]) -> list[str]:
    """Pairs of scenarios with one id, by index only."""
    first: dict[str, int] = {}
    problems: list[str] = []
    for j, scenario in enumerate(scenarios):
        if scenario.id in first:
            problems.append(f"scenarios {first[scenario.id]} and {j} have the same id")
        else:
            first[scenario.id] = j
    return problems


# --------------------------------------------------------------------------- results

OverrideState = Literal["applied", "orphaned", "not_applicable"]


class OverrideResult(OutputModel):
    """How one override of a solved scenario was used."""

    index: int = Field(description="0-based index into the scenario's overrides")
    override: Override = Field(description="The override as given")
    state: OverrideState = Field(
        description=(
            "applied; orphaned: its component, connection or pipe is not in the project; "
            "not applicable: its target has no such value. Orphaned and not-applicable "
            "overrides are kept in the scenario and ignored"
        )
    )
    value: JsonValue = Field(description="The value used, as validated, SI (null unless applied)")
    base_value: JsonValue = Field(
        description=(
            "The base project's value, SI (null unless applied); an unset field gives its default"
        )
    )
    unit: str = Field(description="Trace unit of value and baseValue ('' for none)")
    message: str = Field(description="Why the override was not applied ('' when applied)")


class ScenarioResult(OutputModel):
    """The scenario a result was solved for: every override, with its state, the value used
    and the base value (proposal §3.2)."""

    id: str
    name: str
    description: str | None
    overrides: list[OverrideResult] = Field(description="Every override, in the scenario's order")
