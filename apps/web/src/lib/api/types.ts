/**
 * Convenient names for the generated API types. The Pydantic models in apps/api are the source
 * of truth; regenerate schema.d.ts with `pnpm gen:types` after changing them.
 */
import type { components } from './schema';

type S = components['schemas'];

export type Project = S['Project'];
export type ProjectSettings = S['ProjectSettings'];
export type ProjectMetadata = S['ProjectMetadata'];
export type UnitPreferences = S['UnitPreferences'];
export type SolverOptions = S['SolverOptions'];
export type Port = S['Port'];
export type PortDirection = S['PortDirection'];
export type PipeConnection = S['PipeConnection'];
export type PipingSegment = S['PipingSegment'];
export type PipeDefinition = S['PipeDefinition'];
export type Fitting = S['Fitting'];
export type FittingType = Fitting['type'];
export type FlowCoefficient = S['FlowCoefficient'];
/** A project library pipe spec (Project.pipeLibrary), referred to by PipeDefinition.specId. */
export type PipeSpec = S['PipeSpec'];
/** A project library loss coefficient (Project.resistanceLibrary): a K at its bore, a Cv or a Kv. */
export type ResistanceSpec = S['ResistanceSpec'];
export type ResistanceKind = ResistanceSpec['kind'];
/** A valve's resistance taken from the project library: {kind: 'library', id}. */
export type ResistanceRef = S['ResistanceRef'];
/** A valve's resistance: a coefficient as entered, or a reference to a library entry. */
export type ValveResistance = FlowCoefficient | ResistanceRef;
export type Reservoir = S['Reservoir'];
export type IdealReferenceNode = S['IdealReferenceNode'];
export type Plug = S['Plug'];
export type AssignedFlow = S['AssignedFlow'];
export type TeeBranch = S['TeeBranch'];
export type WyeBranch = S['WyeBranch'];
export type Pump = S['Pump'];
export type IsolationValve = S['IsolationValve'];
export type CheckValve = S['CheckValve'];
export type ControlValve = S['ControlValve'];
export type Equipment = S['Equipment'];
export type RatedPoint = S['RatedPoint'];
export type RatedFlowCoefficient = S['RatedFlowCoefficient'];
export type EquipmentRating = Equipment['rating'];
export type Orifice = S['Orifice'];
export type OrificeTaps = NonNullable<Orifice['taps']>;
export type ReliefValve = S['ReliefValve'];
export type ReliefCapacity = ReliefValve['capacity'];
export type Component = Project['components'][number];
export type ComponentType = Component['type'];
export type PumpCurve = S['PumpCurve'];
export type FlowHeadPoint = S['FlowHeadPoint'];
export type FlowEfficiencyPoint = S['FlowEfficiencyPoint'];
export type FlowNpshrPoint = S['FlowNpshrPoint'];
export type BuiltinFluid = S['BuiltinFluid'];
export type CustomFluid = S['CustomFluid'];
export type FluidDefinition = Project['fluid'];
export type FluidOverrides = S['FluidOverrides'];
export type BuiltinFluidId = BuiltinFluid['fluidId'];
export type Scenario = S['Scenario'];
export type ComponentOverride = S['ComponentOverride'];
export type PipeOverride = S['PipeOverride'];
export type ProjectOverride = S['ProjectOverride'];
export type PipeSpecOverride = S['PipeSpecOverride'];
export type ResistanceEntryOverride = S['ResistanceEntryOverride'];
/** Every override kind: a project library entry's (pipeSpec, resistanceEntry) since the
 * library scenario slice (CLAUDE.md D22). */
export type Override =
	ComponentOverride | PipeOverride | ProjectOverride | PipeSpecOverride | ResistanceEntryOverride;
export type ScenarioResult = S['ScenarioResult'];
export type OverrideResult = S['OverrideResult'];
export type OverrideState = OverrideResult['state'];

export type SolveRequest = S['SolveRequest'];
export type SolveOptions = S['SolveOptions'];
export type SolveResponse = S['SolveResponse'];
export type ErrorResponse = S['ErrorResponse'];
export type TopologyIssue = S['TopologyIssue'];
export type SolvedState = S['SolvedState'];
export type DesignChecks = S['DesignChecks'];
export type DesignCheckResult = S['DesignCheckResult'];
export type NodeResult = S['NodeResult'];
export type LinkResult = S['LinkResult'];
export type PumpResult = S['PumpResult'];
export type ValveResult = S['ValveResult'];
export type EquipmentResult = S['EquipmentResult'];
export type OrificeResult = S['OrificeResult'];
export type ReliefValveResult = S['ReliefValveResult'];
export type BranchResult = S['BranchResult'];
export type BoundaryResult = S['BoundaryResult'];
export type Flag = S['Flag'];
export type ElementTrace = S['ElementTrace'];
export type MethodsSummary = S['MethodsSummary'];
export type MethodsSection = S['MethodsSection'];
export type Trace = S['Trace'];
export type TraceInput = S['TraceInput'];
export type TraceValue = S['TraceValue'];
export type Reference = S['Reference'];
export type ConvergenceReport = S['ConvergenceReport'];
export type ResidualLocation = S['ResidualLocation'];
export type SegmentResult = S['SegmentResult'];
export type FittingResult = S['FittingResult'];
export type PropertySource = S['PropertySource'];
export type MethodVersionInfo = S['MethodVersionInfo'];
export type CurvePoint = S['CurvePoint'];
export type LibraryResponse = S['LibraryResponse'];
export type PipeMaterial = S['PipeMaterial'];
export type PipeSchedule = S['PipeSchedule'];
export type PipeSize = S['PipeSize'];
export type FittingInfo = S['FittingInfo'];
export type FluidInfo = S['FluidInfo'];
export type RangeInfo = S['RangeInfo'];
export type FluidProperties = S['FluidProperties'];
export type SystemCurveRequest = S['SystemCurveRequest'];
export type SystemCurveResponse = S['SystemCurveResponse'];
export type FluidListResponse = S['FluidListResponse'];
export type FluidPropertiesResponse = S['FluidPropertiesResponse'];
export type MethodVersionsResponse = S['MethodVersionsResponse'];

export type PumpGroupCurveRequest = S['PumpGroupCurveRequest'];
export type PumpGroupCurveResponse = S['PumpGroupCurveResponse'];
export type PumpGroupStation = S['PumpGroupStation'];
export type StationPort = S['StationPort'];
export type PumpGroupArrangement = PumpGroupStation['arrangement'];
export type PumpGroupDuty = S['PumpGroupDuty'];
export type PumpGroupDutyMember = S['PumpGroupDutyMember'];
export type PumpGroupDutyCheck = S['PumpGroupDutyCheck'];
export type PumpGroupCurvePoint = S['PumpGroupCurvePoint'];
export type GroupMemberPoint = S['GroupMemberPoint'];
export type PumpGroupSystemPoint = S['PumpGroupSystemPoint'];
export type PumpGroupSystemDutyCheck = S['PumpGroupSystemDutyCheck'];

export type GoalSeekRequest = S['GoalSeekRequest'];
export type GoalSeekResponse = S['GoalSeekResponse'];
export type GoalSeekResult = S['GoalSeekResult'];
export type GoalSeekEvaluation = S['GoalSeekEvaluation'];
export type GoalSeekNote = S['GoalSeekNote'];
export type GoalSeekStop = GoalSeekResult['stopReason'];
export type Goal = S['Goal'];
export type GoalQuantity = Goal['quantity'];
export type GoalResult = S['GoalResult'];
export type ComponentVariable = S['ComponentVariable'];
export type PipeVariable = S['PipeVariable'];
export type ProjectVariable = S['ProjectVariable'];
export type PipeSpecVariable = S['PipeSpecVariable'];
export type ResistanceEntryVariable = S['ResistanceEntryVariable'];
export type GoalVariable =
	ComponentVariable | PipeVariable | ProjectVariable | PipeSpecVariable | ResistanceEntryVariable;
export type VariableResult = S['VariableResult'];
export type StateChange = S['StateChange'];
