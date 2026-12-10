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
}

export interface Delivery {
  id: string;
  name: string;
  archived: boolean;
}

export interface RateEdit {
  grade: string;
  amount: string | null;
}

interface Rate extends RateEdit {
  profileId: string;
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
}

export interface Project extends ProjectSummary {
  versions: Delivery[];
  settings: Settings;
  workTypes: Record<string, { label: string; basis: string | null; coefficient: string | null }>;
  coefficientLabels: Record<string, string>;
  versionLabels: string[];
}

interface ErrorResponse {
  code?: string;
  currentRevision?: number;
  resource?: string;
  detail?: { loc: (string | number)[]; type: string }[];
}

export class ApiError extends Error {
  constructor(public status: number, public response: ErrorResponse) {
    super(status === 404 ? 'Запись не найдена.'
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
