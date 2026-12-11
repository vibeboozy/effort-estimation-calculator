// MODULE: ui
// PURPOSE: Редактирует команду и параметры прогноза, показывает сроки и сценарии параллельности.
// DEPENDENCIES: api.ts, ProjectView.tsx, projectArea.tsx, TaskEffortDetails.tsx.
// DO [CODE-06, CODE-10]: Показывать направления, ограничивающие срок, и причины недоступного результата.

import { useEffect, useState } from 'react';
import { api, decimal, formatDays, projectUrl, type Estimate, type Finish, type Forecast,
  type Project, type Schedule, type Scope } from './api';
import { DeliveryOptions, readScope, scopes, writeArea } from './projectArea';
import type { Save } from './ProjectView';
import { daysPattern } from './TaskEffortDetails';

type DirectionDrafts = Record<string, Record<string, string>>;
const weekdays = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
const percentPattern = '(?:0*[0-9]{1,2}(?:[.,][0-9]*)?|0*100(?:[.,]0*)?|[.,][0-9]+)';
const shown = (value: string | null) => value === null ? '—' : formatDays(value);

function shiftDecimal(value: string, places: number) {
  const [mantissa, exponent = '0'] = decimal(value).toLowerCase().split('e');
  const [integer, fraction = ''] = mantissa.split('.');
  const digits = integer + fraction;
  const point = integer.length + Number(exponent) + places;
  if (point <= 0) return '0.' + '0'.repeat(-point) + digits;
  if (point >= digits.length) return digits + '0'.repeat(point - digits.length);
  return digits.slice(0, point) + '.' + digits.slice(point);
}

function DecimalField({ label, saved, draft, change, percent }: {
  label: string; saved: string; draft?: string; change: (value: string) => void; percent?: boolean;
}) {
  const value = shiftDecimal(saved, percent ? 2 : 0).replace(/^0+(?=[0-9])/, '').replace(/\.0*$/, '')
    .replace(/(\.\d*?[1-9])0+$/, '$1');
  return <>
    <input aria-label={label} inputMode="decimal" required pattern={percent ? percentPattern : daysPattern}
      value={draft ?? value} onChange={(event) => change(event.target.value)} />
    {draft !== undefined && draft !== value && <span className="subtle">Сохранено {value}</span>}
  </>;
}

function directionPayload(drafts: DirectionDrafts) {
  return Object.fromEntries(Object.entries(drafts).map(([id, fields]) => [
    id, Object.fromEntries(Object.entries(fields).map(([field, value]) =>
      [field, field === 'fte' ? decimal(value) : shiftDecimal(value, -2)])),
  ]));
}

function RuleDetails({ rules }: { rules: Schedule['rules'] }) {
  return <details>
    <summary>Правила расчёта</summary>
    <p className="meta">Модель {Object.values(rules)[0]?.modelVersion}</p>
    <ul>{Object.values(rules).map((rule) => <li key={rule.ruleId}><code>{rule.jsonPointer}</code></li>)}</ul>
  </details>;
}

function FinishDates({ title, result }: { title: string; result: Finish }) {
  return <div>
    <h3>{title}</h3>
    <p>{result.startDate} → {result.finishDate ?? '—'}</p>
    {result.finishDate === null ? <p className="meta">{result.reason === 'missing_resource'
      ? 'Укажите ресурс' : 'В календаре недостаточно рабочих дней'}</p>
      : <p className="meta">{result.workingDays} раб. дн. · {result.calendarDays} календ. дн.</p>}
  </div>;
}

function ScheduleEditor({ project, data, path, disabled, save }: {
  project: Project; data: Estimate; path: string; disabled: boolean; save: Save;
}) {
  const schedule = data.schedule;
  const [startDate, setStartDate] = useState<string>();
  const [extras, setExtras] = useState<boolean>();
  const [members, setMembers] = useState<DirectionDrafts>({});
  const dirty = startDate !== undefined || extras !== undefined || Object.keys(members).length > 0;
  const maxDuration = Math.max(0, ...schedule.directions.map((row) => Number(row.duration)));
  const label = (id: string) => project.workTypes[id].label;
  const missing = new Set(schedule.missingResources);
  const hasMissingAutomaticWork = data.rows.some((row) => row.taskId && row.slots.some((slot) =>
    missing.has(slot.workTypeId) && slot.enabled && slot.basis !== null && slot.manualOverride === null &&
    Number(slot.effectiveDays) > 0));
  return <>
    <div className="estimate-totals">
      <div><span>Срок плана</span><strong>{schedule.duration === null ? 'Укажите ресурс'
        : shown(schedule.duration) + ' раб. дн.'}</strong></div>
      <div><span>Объём плана</span><strong>{shown(data.scheduleTotals.days)} чел.-дн.</strong></div>
      <div><span>Команда</span><strong>{shown(schedule.totalFte)} FTE</strong></div>
      <div><span>FTE направлений с работой</span><strong>{shown(schedule.occupiedFte)} FTE</strong></div>
    </div>
    {schedule.missingResources.length > 0 && <div>
      <p className="error">Укажите FTE и занятость для направлений {schedule.missingResources.map(label).join(', ')}.</p>
      {hasMissingAutomaticWork && <p>Для ненужных автоначислений отключите направление в разделе
        {' '}<a href={projectUrl(project.id, 'settings') + location.search + '#automatic-positions'}>
          «Позиции исполнителей»
        </a>.</p>}
    </div>}
    <div className="field-grid">
      <FinishDates title="От даты расчёта" result={schedule.fromCalculationDate} />
      <FinishDates title="От выбранной даты" result={schedule.fromPlanStart} />
    </div>
    <details className="calendar-summary">
      <summary>Календарь расчёта</summary>
      <p>Рабочие дни недели · {schedule.workingWeekdays.map((day) => weekdays[day - 1]).join(', ') || '—'}</p>
      {schedule.calendarExceptions.length > 0 && <ul>{schedule.calendarExceptions.map(({ day, isWorking }) =>
        <li key={day}>{day} · {isWorking ? 'Рабочий день' : 'Выходной'}</li>)}</ul>}
      <a href={projectUrl(project.id, 'settings') + location.search + '#project-calendar'}>Изменить календарь</a>
    </details>
    <form onSubmit={async (event) => {
      event.preventDefault();
      const body = { startDate, includeExtrasInSchedule: extras,
        members: Object.keys(members).length ? directionPayload(members) : undefined };
      if (dirty && await save(path, 'PATCH', body)) {
        setStartDate(undefined);
        setExtras(undefined);
        setMembers({});
      }
    }}>
      <fieldset className="settings-fields" disabled={disabled}>
        <div className="estimate-filters planning-controls">
          <label>Дата начала<input type="date" required min="0001-01-01" max="9999-12-31"
            value={startDate ?? schedule.plan.startDate} onChange={(event) => setStartDate(event.target.value)} /></label>
          <label className="check"><input type="checkbox" checked={extras ?? schedule.plan.includeExtrasInSchedule}
            onChange={(event) => setExtras(event.target.checked)} /> Включать дополнительные работы</label>
        </div>
        <div className="table-scroll"><table className="planning-table">
          <thead><tr><th>Направление</th><th>Чел.-дн.</th><th>Доля, %</th><th>FTE</th><th>Занятость, %</th>
            <th>Мощность, чел.-дн./мес.</th><th>Срок, раб. дн.</th></tr></thead>
          <tbody>{schedule.directions.map((row) => {
            const id = row.workTypeId;
            const change = (field: string, value: string) =>
              setMembers({ ...members, [id]: { ...members[id], [field]: value } });
            const limiting = schedule.limitingWorkTypes.includes(id);
            return <tr key={id} className={limiting ? 'limiting-direction' : undefined}>
              <th scope="row">{label(id)}<span className="subtle">Профилей с трудозатратами · {row.activeSlots}</span></th>
              <td>{shown(row.workDays)}</td><td>{row.share === null ? '—' : shown(shiftDecimal(row.share, 2))}</td>
              <td><DecimalField label={label(id) + ' · FTE'} saved={row.fte} draft={members[id]?.fte}
                change={(value) => change('fte', value)} /></td>
              <td><DecimalField label={label(id) + ' · занятость, %'} saved={row.utilization} percent
                draft={members[id]?.utilization} change={(value) => change('utilization', value)} /></td>
              <td>{shown(row.capacity)}</td>
              <td>{row.duration === null ? <span className="error">Укажите ресурс</span> : <>
                {shown(row.duration)}
                {limiting && <span className="subtle">Максимальный срок</span>}
                {maxDuration > 0 && Number.isFinite(maxDuration) && <div className="duration-track" aria-hidden="true">
                  <span style={{ width: (100 * (Number(row.duration) / maxDuration)) + '%' }} />
                </div>}
              </>}</td>
            </tr>;
          })}</tbody>
        </table></div>
        <p className="meta">Объём для плана · {shown(data.scheduleTotals.days)} чел.-дн.
          Мощность рассчитана на {schedule.capacityDaysPerMonth} рабочих дней в месяце.
          Для срока объём каждого направления округлён до сотых.</p>
        <div className="form-actions"><button className="primary" disabled={!dirty}>Сохранить команду</button></div>
      </fieldset>
    </form>
    <RuleDetails rules={schedule.rules} />
  </>;
}

const scenarioLabels = {
  sequential: 'Последовательно', mixed: 'Частично параллельно', parallel: 'Параллельно',
} as const;

function ForecastEditor({ project, forecast, disabled, save }: {
  project: Project; forecast: Forecast; disabled: boolean; save: Save;
}) {
  const [directions, setDirections] = useState<DirectionDrafts>({});
  const dirty = Object.keys(directions).length > 0;
  const label = (id: string) => project.workTypes[id].label;
  return <>
    <p className="meta">Весь проект · объём сметы и FTE команды проекта</p>
    <div className="estimate-totals">{(Object.keys(scenarioLabels) as (keyof typeof scenarioLabels)[]).map((key) => {
      const scenario = forecast.scenarios[key];
      return <div key={key}><span>{scenarioLabels[key]}</span>
        <strong>{scenario ? shown(scenario.days) + ' раб. дн.' : '—'}</strong>
        {scenario && <span>{shown(scenario.months)} мес.</span>}
      </div>;
    })}</div>
    {forecast.missingResources.length > 0 && <p className="error">Укажите FTE в команде проекта
      или занятость в прогнозе для направлений {forecast.missingResources.map(label).join(', ')}.</p>}
    <p>Средняя параллельность · {shown(shiftDecimal(forecast.averageParallelShare, 2))}%
      по {forecast.directions.length} направлениям, включая направления без работ.</p>
    <details open>
      <summary>Исходные данные и расчёт по направлениям</summary>
      <form onSubmit={async (event) => {
        event.preventDefault();
        if (dirty && await save('/forecast', 'PATCH', { directions: directionPayload(directions) })) setDirections({});
      }}>
        <fieldset className="settings-fields" disabled={disabled}>
          <div className="table-scroll"><table className="planning-table">
            <thead><tr><th>Направление</th><th>Чел.-дн.</th><th>FTE</th><th>Занятость, %</th><th>Параллельность, %</th>
              <th>Часов в день</th><th>Раб. дн.</th><th>Непараллельные дни</th></tr></thead>
            <tbody>{forecast.directions.map((row) => {
              const id = row.workTypeId;
              const change = (field: string, value: string) =>
                setDirections({ ...directions, [id]: { ...directions[id], [field]: value } });
              return <tr key={id}>
                <th scope="row">{label(id)}</th><td>{shown(row.workDays)}</td><td>{shown(row.fte)}</td>
                <td><DecimalField label={label(id) + ' · занятость, %'} saved={row.utilization} percent
                  draft={directions[id]?.utilization} change={(value) => change('utilization', value)} /></td>
                <td><DecimalField label={label(id) + ' · параллельность, %'} saved={row.parallelShare} percent
                  draft={directions[id]?.parallelShare} change={(value) => change('parallelShare', value)} /></td>
                <td>{shown(row.availableHoursPerDay)}</td>
                <td>{row.days === null ? <span className="error">Укажите ресурс</span> : shown(row.days)}</td>
                <td>{shown(row.nonParallelDays)}</td>
              </tr>;
            })}</tbody>
          </table></div>
          <p className="meta">{forecast.hoursPerDay} часов в человеко-дне. Месяцы рассчитаны по {forecast.daysPerMonth} рабочему дню.</p>
          <div className="form-actions"><button className="primary" disabled={!dirty}>Сохранить параметры прогноза</button></div>
        </fieldset>
      </form>
    </details>
    <RuleDetails rules={forecast.rules} />
  </>;
}

export function PlanningView({ page, project, versionId, onAreaChange, disabled, save }: {
  page: 'schedule' | 'forecast'; project: Project; versionId: string; onAreaChange: () => void;
  disabled: boolean; save: Save;
}) {
  const [scope, setScope] = useState(readScope);
  const version = page === 'schedule' && scope !== 'project' ? versionId : '';
  const area = new URLSearchParams({ scope: page === 'schedule' ? scope : 'project' });
  if (version) area.set('versionId', version);
  const query = area.toString();
  const [result, setResult] = useState<{ query: string; data: Estimate }>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const data = result?.query === query ? result.data : undefined;

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    api<Estimate>('/' + project.id + '/estimate?' + query, 'GET', undefined, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setResult({ query, data }); })
      .catch(() => { if (!controller.signal.aborted) setError('Не удалось загрузить расчёт.'); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [project.id, project.revision, query, retry]);

  function setArea(nextScope: Scope, nextVersion: string) {
    writeArea(nextScope, nextVersion);
    setScope(nextScope);
    onAreaChange();
  }

  const editingDisabled = disabled || loading || Boolean(error) || !data || data.revision < project.revision;
  return <section className="panel stack">
    <h2>{page === 'schedule' ? 'Команда и сроки' : 'Прогноз'}</h2>
    {page === 'schedule' && <div className="estimate-filters">
      <label>Область плана<select aria-label="Область плана" value={scope} disabled={disabled}
        onChange={(event) => setArea(event.target.value as Scope, versionId)}>
        {Object.entries(scopes).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
      </select></label>
      {scope !== 'project' && <label>Поставка<select aria-label="Поставка" value={versionId} disabled={disabled}
        onChange={(event) => setArea(scope, event.target.value)}>
        <DeliveryOptions project={project} />
      </select></label>}
    </div>}
    {loading && <p className="meta" role="status">Обновляем расчёт…</p>}
    {error && <p className="error" role="alert">{error} <button onClick={() => setRetry(retry + 1)}>Повторить</button></p>}
    {data && (page === 'schedule' ?
      <ScheduleEditor key={query} project={project} data={data} disabled={editingDisabled} save={save}
        path={'/teams/' + scope + (version ? '?versionId=' + encodeURIComponent(version) : '')} />
      : <ForecastEditor project={project} forecast={data.forecast} disabled={editingDisabled} save={save} />)}
  </section>;
}
