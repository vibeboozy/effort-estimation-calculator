// MODULE: ui
// PURPOSE: Редактирует проектные ставки, позиции, коэффициенты, календарь и параметры предложения.
// DEPENDENCIES: api.ts, команда сохранения из ProjectView.tsx.

import { useState } from 'react';
import { decimal, type CalendarException, type Project, type RateEdit, type SlotEdit } from './api';

type DecimalField = 'margin1' | 'margin2' | 'vatProjectLabor' | 'vatExpenses' | 'vatVersion';

interface Draft {
  reserveVersionId?: string;
  decimals?: Partial<Record<DecimalField, string>>;
  rates?: Record<string, Partial<RateEdit>>;
  slots?: Record<string, Partial<SlotEdit>>;
  coefficients?: Record<string, string>;
  workingWeekdays?: number[];
  calendarExceptions?: CalendarException[];
}

const weekdays = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
const basisLabels: Record<string, string> = {
  development: 'дни Backend и Frontend',
  effective_frontend: 'принятые дни Frontend',
  effective_specification: 'принятые дни ТЗ',
  'backend_slot_1 + frontend_slot_1': 'дни первых позиций Backend и Frontend',
  'sum(other_effective_work_types)': 'принятые дни остальных видов работ',
};
const otherCoefficientBases: Record<string, string> = {
  risk: 'Резерв · принятые дни основных работ',
  warranty: 'Дни гарантии · трудоёмкость и годы гарантии',
  sla: 'Дни SLA · трудоёмкость и годы SLA',
};

function updatePayload(project: Project, draft: Draft) {
  const { decimals, rates, slots, coefficients, reserveVersionId, ...calendar } = draft;
  const { margin1, margin2, ...vat } = decimals ?? {};
  return {
    ...calendar,
    ...Object.fromEntries(Object.entries(vat).map(([field, value]) => [field, decimal(value)])),
    margins: margin1 === undefined && margin2 === undefined ? undefined : [
      decimal(margin1 ?? project.margins[0]), decimal(margin2 ?? project.margins[1]),
    ],
    reserveVersionId: reserveVersionId === undefined ? undefined : reserveVersionId || null,
    rates: rates && Object.fromEntries(project.settings.rates.filter((rate) => rates[rate.profileId]).map((rate) => {
      const edit = rates[rate.profileId];
      const amount = edit.amount === undefined ? rate.amount : edit.amount;
      return [rate.profileId, { grade: edit.grade ?? rate.grade, amount: amount?.trim() ? decimal(amount) : null }];
    })),
    slots: slots && Object.fromEntries(project.settings.slots.filter((slot) => slots[slot.slotId]).map((slot) => {
      const edit = slots[slot.slotId];
      return [slot.slotId, { profileId: edit.profileId ?? slot.profileId, enabled: edit.enabled ?? slot.enabled }];
    })),
    coefficients: coefficients && Object.fromEntries(Object.entries(coefficients).map(([key, value]) => [key, decimal(value)])),
  };
}

function DecimalInput({ label, value, saved, change, required = true }: {
  label: string; value: string; saved?: string; change: (value: string) => void; required?: boolean;
}) {
  return <label>{label}
    <input required={required} inputMode="decimal"
      pattern="(?:[+]?[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)(?:[eE](?:[+]|-)?[0-9]+)?"
      value={value} onChange={(event) => change(event.target.value)} />
    {saved !== undefined && saved !== value && <span className="subtle">Сохранено {saved || '—'}</span>}
  </label>;
}

export function SettingsEditor({ project, disabled, save }: {
  project: Project; disabled: boolean; save: (body: object) => Promise<boolean>;
}) {
  const [draft, setDraft] = useState<Draft>({});
  const [day, setDay] = useState('');
  const [isWorking, setIsWorking] = useState(false);
  const [calendarError, setCalendarError] = useState('');
  const settings = project.settings;
  const workingWeekdays = draft.workingWeekdays ?? settings.workingWeekdays;
  const calendarExceptions = draft.calendarExceptions ?? settings.calendarExceptions;
  const setDate = () => {
    if (!day || calendarExceptions.some((entry) => entry.day === day)) {
      setCalendarError(day ? 'Исключение для этой даты уже есть.' : 'Укажите дату исключения.');
      return;
    }
    setDraft({ ...draft, calendarExceptions: [...calendarExceptions, { day, isWorking }]
      .sort((a, b) => a.day.localeCompare(b.day)) });
    setCalendarError('');
    setDay('');
  };

  const fractions: [DecimalField, string, string][] = [
    ['margin1', 'Маржа 1', project.margins[0]],
    ['margin2', 'Маржа 2', project.margins[1]],
    ['vatProjectLabor', 'НДС на работы проекта', settings.vatProjectLabor],
    ['vatExpenses', 'НДС на расходы', settings.vatExpenses],
    ['vatVersion', 'НДС на работы поставки', settings.vatVersion],
  ];

  return <form className="stack" onSubmit={async (event) => {
    event.preventDefault();
    if (await save(updatePayload(project, draft))) setDraft({});
  }} onInvalid={(event) => {
    const input = event.target as HTMLInputElement;
    const section = input.closest('details');
    if (section) section.open = true;
  }}>
    <fieldset disabled={disabled} className="settings-fields">
      <details className="panel" open>
        <summary>Правила оценки</summary>
        <label>Поставка для резерва
          <select value={draft.reserveVersionId ?? settings.reserveVersionId ?? ''}
            onChange={(event) => setDraft({ ...draft, reserveVersionId: event.target.value })}>
            <option value="">Общие работы</option>
            {project.versions.map((version) => <option key={version.id} value={version.id}>
              {version.name}{version.archived && ' (в архиве)'}
            </option>)}
          </select>
        </label>
        <div className="field-grid">
          {settings.coefficients.map(({ coefficientId: key, value }) => {
            const work = Object.values(project.workTypes).filter((entry) => entry.coefficient === key);
            return <div key={key}>
              <DecimalInput label={project.coefficientLabels[key] ?? key} saved={value}
                value={draft.coefficients?.[key] ?? value}
                change={(next) => setDraft({ ...draft, coefficients: { ...draft.coefficients, [key]: next } })} />
              {work.map((entry) => <span className="subtle" key={entry.label}>
                {entry.label}{entry.basis && ' · ' + (basisLabels[entry.basis] ?? entry.basis)}
              </span>)}
              {otherCoefficientBases[key] && <span className="subtle">{otherCoefficientBases[key]}</span>}
            </div>;
          })}
        </div>
      </details>
      <details className="panel" id="rate-settings" open={location.hash === '#rate-settings' || undefined}>
        <summary>Профили и ставки, ₽/ч</summary>
        <div className="field-grid">
          {settings.rates.map((rate) => {
            const key = rate.profileId;
            const edit = draft.rates?.[key];
            const update = (patch: Partial<RateEdit>) => setDraft({
              ...draft, rates: { ...draft.rates, [key]: { ...edit, ...patch } },
            });
            return <div className="field-card" key={key}>
              <label>Грейд · {key}<input required maxLength={200} value={edit?.grade ?? rate.grade}
                onChange={(event) => update({ grade: event.target.value })} /></label>
              <DecimalInput label={'Ставка · ' + key} required={false} saved={rate.amount ?? ''}
                value={edit?.amount ?? rate.amount ?? ''} change={(amount) => update({ amount })} />
            </div>;
          })}
        </div>
      </details>
      <details className="panel">
        <summary>Позиции исполнителей</summary>
        <div className="stack">
          {settings.slots.map((slot) => {
            const key = slot.slotId;
            const edit = draft.slots?.[key];
            const update = (patch: Partial<SlotEdit>) => setDraft({
              ...draft, slots: { ...draft.slots, [key]: { ...edit, ...patch } },
            });
            return <div className="inline-form slot" key={key}>
              <label>{project.workTypes[slot.workTypeId]?.label ?? slot.workTypeId} · {slot.position + 1}
                <select value={edit?.profileId ?? slot.profileId} onChange={(event) => update({ profileId: event.target.value })}>
                  {settings.rates.map((rate) => <option key={rate.profileId} value={rate.profileId}>{rate.profileId}</option>)}
                </select>
              </label>
              <label className="check"><input type="checkbox" checked={edit?.enabled ?? slot.enabled}
                onChange={(event) => update({ enabled: event.target.checked })} /> Участвует в авторасчёте</label>
            </div>;
          })}
        </div>
      </details>
      <details className="panel" id="project-calendar" open={location.hash === '#project-calendar' || undefined}>
        <summary>Рабочий календарь</summary>
        <fieldset className="weekdays">
          <legend>Рабочие дни недели</legend>
          {weekdays.map((label, index) => {
            const number = index + 1;
            return <label className="check" key={label}>
              <input type="checkbox" checked={workingWeekdays.includes(number)} onChange={(event) => setDraft({
                ...draft, workingWeekdays: event.target.checked
                  ? [...workingWeekdays, number] : workingWeekdays.filter((value) => value !== number),
              })} /> {label}
            </label>;
          })}
        </fieldset>
        <h3>Исключения</h3>
        <ul className="clean-list">
          {calendarExceptions.map((entry) => <li className="inline-form" key={entry.day}>
            <time dateTime={entry.day}>{entry.day}</time>
            <span>{entry.isWorking ? 'Рабочий день' : 'Выходной'}</span>
            <button type="button" aria-label={'Убрать исключение ' + entry.day} onClick={() => setDraft({
              ...draft, calendarExceptions: calendarExceptions.filter((item) => item.day !== entry.day),
            })}>Убрать</button>
          </li>)}
        </ul>
        <div className="inline-form">
          <label>Дата исключения<input type="date" value={day} onChange={(event) => setDay(event.target.value)} /></label>
          <label>Тип дня<select value={String(isWorking)} onChange={(event) => setIsWorking(event.target.value === 'true')}>
            <option value="false">Выходной</option><option value="true">Рабочий день</option>
          </select></label>
          <button type="button" onClick={setDate}>Добавить исключение</button>
        </div>
        {calendarError && <p role="alert" className="error">{calendarError}</p>}
      </details>
      <details className="panel" id="commercial-settings" open={location.hash === '#commercial-settings' || undefined}>
        <summary>Маржи и НДС</summary>
        <p>Введите долю единицы, например 0,25 для 25%.</p>
        <div className="field-grid">
          {fractions.map(([key, label, value]) => <DecimalInput key={key} label={label} saved={value}
            value={draft.decimals?.[key] ?? value}
            change={(next) => setDraft({ ...draft, decimals: { ...draft.decimals, [key]: next } })} />)}
        </div>
      </details>
      <div className="form-actions">
        <button className="primary" disabled={!Object.keys(draft).length}>Сохранить параметры</button>
        {Object.keys(draft).length > 0 && <button type="button" onClick={() => setDraft({})}>Отменить правки</button>}
      </div>
    </fieldset>
  </form>;
}
