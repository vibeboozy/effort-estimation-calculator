// MODULE: ui
// PURPOSE: Показывает справочник ставок и редактирует коэффициенты, позиции, календарь и параметры предложения.
// DEPENDENCIES: api.ts, команда сохранения из ProjectView.tsx.

import { useState } from 'react';
import { decimal, formatMoney, type CalendarException, type Project } from './api';
import { ProfileAutocomplete } from './ProfileAutocomplete';

type DecimalField = 'margin1' | 'margin2' | 'vatProjectLabor' | 'vatExpenses' | 'vatVersion';

interface Draft {
  reserveVersionId?: string;
  decimals?: Partial<Record<DecimalField, string>>;
  coefficients?: Record<string, string>;
  workingWeekdays?: number[];
  calendarExceptions?: CalendarException[];
  disabledAutoWorkTypes?: string[];
  automaticProfiles?: Record<string, string[]>;
}

const weekdays = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
const basisLabels: Record<string, string> = {
  development: 'дни Backend и Frontend',
  effective_frontend: 'принятые дни Frontend',
  effective_specification: 'принятые дни ТЗ',
  'backend_slot_1 + frontend_slot_1': 'принятые дни Lead Backend и Frontend',
  'sum(other_effective_work_types)': 'принятые дни остальных видов работ',
};
const otherCoefficientBases: Record<string, string> = {
  risk: 'Резерв · принятые дни функциональных задач',
  warranty: 'Дни гарантии · трудоёмкость и годы гарантии',
  sla: 'Дни SLA · трудоёмкость и годы SLA',
};

function updatePayload(project: Project, draft: Draft) {
  const { decimals, coefficients, reserveVersionId, ...fields } = draft;
  const { margin1, margin2, ...vat } = decimals ?? {};
  return {
    ...fields,
    ...Object.fromEntries(Object.entries(vat).map(([field, value]) => [field, decimal(value)])),
    margins: margin1 === undefined && margin2 === undefined ? undefined : [
      decimal(margin1 ?? project.margins[0]), decimal(margin2 ?? project.margins[1]),
    ],
    reserveVersionId: reserveVersionId === undefined ? undefined : reserveVersionId || null,
    coefficients: coefficients && Object.fromEntries(Object.entries(coefficients).map(([key, value]) => [key, decimal(value)])),
  };
}

function DecimalInput({ label, value, saved, change, hideLabel }: {
  label: string; value: string; saved?: string; change: (value: string) => void; hideLabel?: boolean;
}) {
  return <label>{!hideLabel && label}
    <input required inputMode="decimal" aria-label={hideLabel ? label : undefined}
      pattern="(?:[+]?[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)(?:[eE](?:[+]|-)?[0-9]+)?"
      value={value} onChange={(event) => change(event.target.value)} />
    {saved !== undefined && saved !== value && <span className="subtle">Сохранено {saved || '—'}</span>}
  </label>;
}

function matches(query: string, ...values: string[]) {
  const text = values.join(' ').toLocaleLowerCase('ru');
  return query.toLocaleLowerCase('ru').trim().split(/\s+/).every((word) => text.includes(word));
}

export function SettingsEditor({ project, disabled, save }: {
  project: Project; disabled: boolean; save: (body: object) => Promise<boolean>;
}) {
  const [draft, setDraft] = useState<Draft>({});
  const [day, setDay] = useState('');
  const [isWorking, setIsWorking] = useState(false);
  const [calendarError, setCalendarError] = useState('');
  const [ruleSearch, setRuleSearch] = useState('');
  const [rateSearch, setRateSearch] = useState('');
  const settings = project.settings;
  const excluded = draft.disabledAutoWorkTypes ?? settings.disabledAutoWorkTypes;
  const automatic = Object.entries(project.workTypes).filter(([, work]) => work.automatic);
  const rates = settings.rates.filter((rate) => matches(rateSearch, rate.profileId, rate.grade, rate.amount ?? ''));
  const rules = settings.coefficients.map(({ coefficientId: key, value }) => {
    const label = project.coefficientLabels[key] ?? key;
    const bases = Object.values(project.workTypes).filter((entry) => entry.coefficient === key)
      .map((entry) => entry.label + (entry.basis ? ' · ' + (basisLabels[entry.basis] ?? entry.basis) : ''));
    if (otherCoefficientBases[key]) bases.push(otherCoefficientBases[key]);
    return { key, value, label, bases };
  });
  const visibleRules = rules.filter(({ key, label, bases }) => matches(ruleSearch, key, label, ...bases));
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
    if (input.closest('tr[hidden]')) {
      setRuleSearch('');
      requestAnimationFrame(() => { input.focus(); input.reportValidity(); });
    }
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
        <label className="settings-search">Поиск по правилам
          <input type="search" value={ruleSearch} onChange={(event) => setRuleSearch(event.target.value)} />
        </label>
        <div className="table-scroll"><table className="settings-table">
          <thead><tr><th>Правило</th><th>База расчёта</th><th>Коэффициент</th></tr></thead>
          <tbody>{rules.map(({ key, value, label, bases }) =>
            <tr key={key} hidden={!visibleRules.some((rule) => rule.key === key)}>
              <th scope="row">{label}</th>
              <td>{bases.join(' / ') || '—'}</td>
              <td><DecimalInput label={label} hideLabel saved={value}
                value={draft.coefficients?.[key] ?? value}
                change={(next) => setDraft({ ...draft, coefficients: { ...draft.coefficients, [key]: next } })} /></td>
            </tr>)}
            {!visibleRules.length && <tr><td colSpan={3}>Правила не найдены.</td></tr>}
          </tbody>
        </table></div>
      </details>
      <details className="panel" id="rate-settings">
        <summary>Профили и ставки, ₽/ч</summary>
        <label className="settings-search">Поиск по профилям и ставкам
          <input type="search" value={rateSearch} onChange={(event) => setRateSearch(event.target.value)} />
        </label>
        <div className="table-scroll"><table className="settings-table">
          <thead><tr><th>Профиль</th><th>Грейд</th><th>Ставка, ₽/ч</th></tr></thead>
          <tbody>{rates.map((rate) => <tr key={rate.profileId}>
            <th scope="row">{rate.profileId}</th><td>{rate.grade}</td>
            <td>{formatMoney(rate.amount)}</td>
          </tr>)}
            {!rates.length && <tr><td colSpan={3}>Профили не найдены.</td></tr>}
          </tbody>
        </table></div>
      </details>
      <details className="panel" id="automatic-positions">
        <summary>Позиции исполнителей</summary>
        <p>Включите нужные виды работ и выберите профили для авторасчёта функциональных задач.</p>
        <div className="table-scroll"><table className="settings-table automatic-positions">
          <thead><tr><th>Вид работы</th><th>Профили по умолчанию</th><th>Авторасчёт</th></tr></thead>
          <tbody>{automatic.map(([id, work]) => {
            const profiles = draft.automaticProfiles?.[id] ?? [...new Set(
              settings.slots.filter((slot) => slot.workTypeId === id && slot.enabled).map((slot) => slot.profileId),
            )];
            const enabled = !excluded.includes(id);
            const updateProfiles = (next: string[]) => setDraft({
              ...draft, automaticProfiles: { ...draft.automaticProfiles, [id]: next },
            });
            return <tr key={id}>
              <th scope="row">{work.label}</th>
              <td>
                {profiles.length > 0 && <ul className="assigned-profiles">
                  {profiles.map((profile) => <li key={profile}>
                    <span>{profile}</span>
                    <button type="button" aria-label={'Удалить профиль ' + profile + ' · ' + work.label}
                      onClick={() => updateProfiles(profiles.filter((item) => item !== profile))}>Удалить</button>
                  </li>)}
                </ul>}
                {enabled && !profiles.length && <p className="meta">Выберите хотя бы один профиль для расчёта по проекту.</p>}
                <ProfileAutocomplete label={'Добавить профиль · ' + work.label}
                  profiles={settings.rates.map((rate) => rate.profileId).filter((profile) => !profiles.includes(profile))}
                  disabled={disabled} onSelect={(profile) => updateProfiles([...profiles, profile])} />
              </td>
              <td><label className="check"><input type="checkbox" checked={enabled} aria-label={'Авторасчёт · ' + work.label}
                onChange={(event) => {
                  setDraft({ ...draft, disabledAutoWorkTypes: event.target.checked
                    ? excluded.filter((workId) => workId !== id) : [...excluded, id] });
                }} /> {enabled ? 'Включён' : 'Выключен'}</label></td>
            </tr>;
          })}</tbody>
        </table></div>
        <h3>Профили, выбранные в задачах</h3>
        {(project.selectedPositions ?? []).length ? <div className="table-scroll"><table className="settings-table">
          <thead><tr><th>Вид работы</th><th>Профиль</th><th>Задач</th><th>С авторасчётом</th></tr></thead>
          <tbody>{project.selectedPositions.map((position) => <tr key={JSON.stringify([position.workTypeId, position.profileId])}>
            <th scope="row">{project.workTypes[position.workTypeId]?.label}</th>
            <td>{position.profileId}</td><td>{position.tasks}</td>
            <td>{settings.disabledAutoWorkTypes.includes(position.workTypeId) ? 0 : position.automaticTasks}</td>
          </tr>)}</tbody>
        </table></div> : <p className="meta">В задачах пока нет выбранных профилей.</p>}
      </details>
      <details className="panel" id="project-calendar">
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
      <details className="panel" id="commercial-settings">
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
