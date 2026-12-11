// MODULE: ui
// PURPOSE: Описывает контракты клиента, отправляет запросы и форматирует результаты оценки.
// DEPENDENCIES: api, Fetch API и Intl браузера.
// CRITICAL [CODE-02]: Передавать дробные значения строками и округлять числовые результаты при выводе.

export interface ProjectSummary {
  id: string;
  name: string;
  archived: boolean;
  revision: number;
  modelVersion: string;
  updatedAt: string;
  margins: [string, string];
  effortDays: string | null;
  priceWithVat: string | null;
  pricesWithVat: [string | null, string | null];
}

export interface Delivery {
  id: string;
  name: string;
  archived: boolean;
}

interface Rate {
  profileId: string;
  grade: string;
  amount: string | null;
  currency: 'RUB';
  unit: 'hour';
}

export interface SlotEdit {
  profileId: string;
  enabled: boolean;
}

interface Slot extends SlotEdit {
  slotId: string;
  workTypeId: string;
  position: number;
}

export interface CalendarException {
  day: string;
  isWorking: boolean;
}

interface Settings {
  rates: Rate[];
  slots: Slot[];
  coefficients: { coefficientId: string; value: string }[];
  reserveVersionId: string | null;
  vatProjectLabor: string;
  vatExpenses: string;
  vatVersion: string;
  workingWeekdays: number[];
  calendarExceptions: CalendarException[];
  disabledAutoWorkTypes: string[];
}

export interface Project extends ProjectSummary {
  versions: Delivery[];
  settings: Settings;
  workTypes: Record<string, { label: string; basis: string | null; coefficient: string | null; automatic: boolean }>;
  selectedPositions: { workTypeId: string; profileId: string; tasks: number; automaticTasks: number }[];
  coefficientLabels: Record<string, string>;
  versionLabels: string[];
}

export type Scope = 'project' | 'version_with_shared' | 'version_only';
export type TaskGroup = 'preliminary' | 'functional' | 'extra';

interface RuleReference {
  modelVersion: string;
  ruleId: string;
  jsonPointer: string;
}

export interface SlotEffort {
  slotId: string;
  workTypeId: string;
  profileId: string;
  custom: boolean;
  autoCalculate: boolean;
  projectDefault: boolean;
  rule: RuleReference;
  acceptanceRule: RuleReference;
  basis: string | null;
  basisDays: string | null;
  coefficient: string | null;
  enabled: boolean;
  divisor: number | null;
  enteredDays: string;
  manualOverride: string | null;
  calculatedDays: string;
  effectiveDays: string;
}

interface Totals {
  days: string;
  byWorkType: Record<string, string>;
}

export interface EffortRow {
  taskId: string | null;
  versionId: string | null;
  group: TaskGroup | 'reserve';
  position: number;
  description: string;
  jira: string | null;
  explicitPositions: boolean;
  slots: SlotEffort[];
  totals: Totals;
}

export interface Estimate {
  revision: number;
  rows: EffortRow[];
  totals: Totals;
  projectTotals: Totals;
  scheduleTotals: Totals;
  includeExtrasInSchedule: boolean;
  schedule: Schedule;
  forecast: Forecast;
  budget: Budget;
}

export interface Price {
  net: string;
  vat: string;
  gross: string;
}

export interface BudgetArticle {
  id: 'labor' | 'warranty' | 'sla' | 'expenses';
  days: string | null;
  cost: string | null;
  vatRate: string;
  included: boolean;
  prices: [Price | null, Price | null];
}

interface LaborCost {
  days: string;
  cost: string | null;
}

export interface SlotCost {
  slotId: string;
  workTypeId: string;
  profileId: string;
  grade: string;
  hourlyRate: string | null;
  dailyRate: string | null;
  labor: LaborCost;
  warranty: LaborCost;
  sla: LaborCost;
}

export interface Expense {
  id: string;
  subject: string;
  owner: string;
  quantity: string;
  unitCost: string;
  comment: string;
  cost: string;
}

export interface Budget {
  hoursPerDay: number;
  warrantyCoefficient: string;
  slaCoefficient: string;
  warrantyYears: number;
  slaYears: number;
  margins: [string, string];
  articles: BudgetArticle[];
  slots: SlotCost[];
  expenses: Expense[];
  missingRateProfiles: string[];
  laborCost: string | null;
  totalCost: string | null;
  totals: [Price | null, Price | null];
  rules: Record<string, RuleReference>;
}

export interface Finish {
  startDate: string;
  finishDate: string | null;
  workingDays: number | null;
  calendarDays: number | null;
  reason: 'missing_resource' | 'calendar_exhausted' | null;
}

export interface Schedule {
  plan: { startDate: string; includeExtrasInSchedule: boolean };
  directions: {
    workTypeId: string; fte: string; utilization: string; workDays: string; durationInputDays: string;
    share: string | null; capacity: string; duration: string | null; activeSlots: number;
  }[];
  duration: string | null;
  limitingWorkTypes: string[];
  missingResources: string[];
  totalFte: string;
  occupiedFte: string;
  workingWeekdays: number[];
  calendarExceptions: CalendarException[];
  capacityDaysPerMonth: number;
  fromCalculationDate: Finish;
  fromPlanStart: Finish;
  rules: Record<string, RuleReference>;
}

export interface Forecast {
  directions: {
    workTypeId: string; fte: string; utilization: string; parallelShare: string; workDays: string;
    availableHoursPerDay: string; days: string | null; nonParallelDays: string | null;
  }[];
  averageParallelShare: string;
  missingResources: string[];
  hoursPerDay: number;
  daysPerMonth: number;
  scenarios: Record<'sequential' | 'mixed' | 'parallel', { days: string; months: string } | null>;
  rules: Record<string, RuleReference>;
}

interface ErrorResponse {
  code?: string;
  currentRevision?: number;
  resource?: string;
  detail?: { loc: (string | number)[]; type: string }[];
}

export class ApiError extends Error {
  constructor(public status: number, public response: ErrorResponse) {
    super(response.resource === 'duplicate_task_profile' ? 'Профиль уже есть в этом виде работ задачи.'
      : status === 404 ? 'Запись не найдена.'
      : status === 422 ? 'Проверьте введённые данные.'
        : 'Не удалось выполнить запрос.');
  }
}

export async function api<T>(path = '', method = 'GET', body?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch('/api/v1/projects' + path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    signal,
    cache: 'no-store',
  });
  const result = await response.json().catch(() => null);
  if (!response.ok || result === null) {
    throw new ApiError(response.status, result ?? {});
  }
  return result as T;
}

export const projectUrl = (id: string, page = 'estimate') => '/projects/' + id + '/' + page;
export const decimal = (input: string) => input.trim().replace(',', '.');

const dayFormat = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const formatDays = (value: string) =>
  // Intl.NumberFormat accepts exact decimal strings. The TypeScript declaration predates that support.
  dayFormat.format(value as unknown as number);

const moneyFormat = new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB' });
const percentFormat = new Intl.NumberFormat('ru-RU', { style: 'percent', maximumFractionDigits: 20 });
export const formatMoney = (value: string | null) =>
  value === null ? '—' : moneyFormat.format(value as unknown as number);
export const formatPercent = (value: string) => percentFormat.format(value as unknown as number);
