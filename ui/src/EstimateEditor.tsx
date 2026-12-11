// MODULE: ui
// PURPOSE: Редактирует задачи и показывает трудоёмкость выбранной области и всего проекта.
// DEPENDENCIES: api.ts, ProjectView.tsx, projectArea.tsx, TaskEffortDetails.tsx.
// DO [CODE-05, CODE-06]: Вводить допработы вручную и применять их переключатель к объёму плана.
// DO [CODE-09]: Поддерживать клавиатурный ввод, фокус при ошибке и подтверждение удаления заполненной задачи.

import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { api, decimal, formatDays, projectUrl, type EffortRow, type Estimate, type Project, type Scope,
  type SlotEffort, type TaskGroup } from './api';
import type { Save } from './ProjectView';
import { areaSearch, DeliveryOptions, readScope, scopes, writeArea } from './projectArea';
import { daysPattern, TaskEffortDetails, type SlotDraft } from './TaskEffortDetails';

const groups: Record<TaskGroup | 'reserve', string> = {
  preliminary: 'Обследование и подготовка', functional: 'Функциональные задачи',
  reserve: 'Резерв', extra: 'Дополнительные работы',
};
const validDays = new RegExp('^(?:' + daysPattern + ')$');
const nonzero = (value: string) => /[1-9]/.test(value.split(/[eE]/)[0]);

interface TaskDraft {
  description?: string;
  versionId?: string | null;
  group?: TaskGroup;
  jira?: string | null;
  slots?: Record<string, SlotDraft>;
}

function slotBody(slot: SlotEffort | undefined, draft: SlotDraft) {
  const manual = draft.manualOverride === undefined ? slot?.manualOverride ?? null : draft.manualOverride;
  return {
    enteredDays: decimal(draft.enteredDays ?? slot?.enteredDays ?? '') || '0',
    manualOverride: manual === null ? null : decimal(manual),
    profileId: draft.profileId,
    workTypeId: draft.workTypeId,
    autoCalculate: draft.autoCalculate,
  };
}

function TaskRow({ row, project, draft, change, clear, disabled, filter, save, focusOnMount }: {
  row: EffortRow & { taskId: string; group: TaskGroup };
  project: Project; draft: TaskDraft; change: (value: TaskDraft) => void; clear: () => void;
  disabled: boolean; filter: string; save: Save; focusOnMount: boolean;
}) {
  const path = '/tasks/' + row.taskId;
  const form = 'task-' + row.taskId;
  const [expanded, setExpanded] = useState(false);
  const [detailWork, setDetailWork] = useState('');
  const [error, setError] = useState<{ slot: string; field: 'entered' | 'manual' }>();
  const descriptionInput = useRef<HTMLInputElement>(null);
  const dirty = Object.keys(draft).length > 0;
  const needsEstimate = !nonzero(row.totals.days) && !Object.values(draft.slots ?? {})
    .some((slot) => !slot.deleted && (nonzero(slot.enteredDays ?? '') || nonzero(slot.manualOverride ?? '')));
  const name = row.description.trim() || 'Без названия';
  const changeSlot = (id: string, value: SlotDraft) =>
    change({ ...draft, slots: { ...draft.slots, [id]: { ...draft.slots?.[id], ...value } } });

  useEffect(() => {
    if (focusOnMount) descriptionInput.current?.focus();
  }, [focusOnMount]);

  useEffect(() => {
    if (error && expanded) {
      const field = document.getElementById(form + '-' + error.field + '-' + encodeURIComponent(error.slot));
      const details = field?.closest('details');
      if (details) details.open = true;
      (field ?? document.getElementById(form + '-error'))?.focus();
    } else if (expanded && detailWork) {
      document.getElementById(form + '-' + detailWork)?.querySelector('summary')?.focus();
    }
  }, [detailWork, error, expanded, form]);

  async function submit() {
    setError(undefined);
    const { slots: changes, ...fields } = draft;
    const edits: Record<string, ReturnType<typeof slotBody>> = {};
    const deleteSlots: string[] = [];
    for (const [id, current] of Object.entries(changes ?? {})) {
      const slot = row.slots.find((item) => item.slotId === id);
      if (current.deleted) {
        if (slot) deleteSlots.push(id);
        continue;
      }
      const invalid = (value: string | null | undefined) => value && !validDays.test(value.trim());
      const field = invalid(current.enteredDays) ? 'entered' : invalid(current.manualOverride) ? 'manual' : undefined;
      if (field) {
        setExpanded(true);
        setDetailWork(current.workTypeId ?? slot?.workTypeId ?? '');
        setError({ slot: id, field });
        return;
      }
      edits[id] = slotBody(slot, current);
    }
    if (dirty && await save(path, 'PATCH', {
      ...fields, ...(changes && { slots: edits, deleteSlots }),
    })) clear();
  }

  async function auto(slot: SlotEffort) {
    const changes = { ...draft.slots, [slot.slotId]: { ...draft.slots?.[slot.slotId], manualOverride: null } };
    change({ ...draft, slots: changes });
    if (await save(path, 'PATCH', { slots: { [slot.slotId]: slotBody(slot, { manualOverride: null }) } })) {
      const remaining = { ...draft.slots };
      const pending = { ...remaining[slot.slotId] };
      delete pending.manualOverride;
      if (Object.keys(pending).length) remaining[slot.slotId] = pending;
      else delete remaining[slot.slotId];
      const { slots: _slots, ...fields } = draft;
      if (Object.keys(remaining).length) change({ ...fields, slots: remaining });
      else if (Object.keys(fields).length) change(fields);
      else clear();
    }
  }

  return <>
    <tr>
      <td className="task-description">
        <form id={form} noValidate onSubmit={(event) => { event.preventDefault(); void submit(); }} />
        <div className="task-title">
          <input aria-label={'Описание задачи · ' + name} ref={descriptionInput} form={form} maxLength={4000}
            placeholder="Опишите задачу" value={draft.description ?? row.description} disabled={disabled}
            onChange={(event) => change({ ...draft, description: event.target.value })} />
          {dirty && <span className="task-draft">Черновик</span>}
        </div>
        {row.jira && <span className="subtle">{row.jira}</span>}
      </td>
      <td><select aria-label={'Поставка · ' + name} disabled={disabled}
        value={(draft.versionId === undefined ? row.versionId : draft.versionId) ?? ''}
        onChange={(event) => change({ ...draft, versionId: event.target.value || null })}>
        <DeliveryOptions project={project} />
      </select></td>
      <td className="effort-value">{formatDays(row.totals.byWorkType.backend ?? '0')}</td>
      <td className="effort-value">{formatDays(row.totals.byWorkType.frontend ?? '0')}</td>
      <td className="effort-number">{formatDays(row.totals.days)}</td>
      <td className="task-actions">
        <div>
          <button form={form} className={dirty ? 'primary' : undefined} disabled={disabled || !dirty}>Сохранить</button>
          <button type="button" aria-expanded={expanded} aria-controls={form + '-details'}
            onClick={() => { setExpanded(!expanded); setDetailWork(''); setError(undefined); }}>
            {expanded ? 'Свернуть' : 'Детали'}
          </button>
          {needsEstimate && !expanded && <span className="effort-hint" tabIndex={0} role="img"
            aria-label="Укажите трудозатраты в «Деталях»." data-tooltip="Укажите трудозатраты в «Деталях».">i</span>}
        </div>
      </td>
    </tr>
    {expanded && <tr><td colSpan={6} id={form + '-details'} className="task-details">
      <div className="task-controls">
        <label>Группа
            <select aria-label="Группа" value={draft.group ?? row.group} disabled={disabled}
            onChange={(event) => change({ ...draft, group: event.target.value as TaskGroup })}>
            {Object.entries(groups).filter(([id]) => id !== 'reserve').map(([id, label]) =>
              <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        <label>Jira
          <input maxLength={200} disabled={disabled} value={(draft.jira === undefined ? row.jira : draft.jira) ?? ''}
            onChange={(event) => change({ ...draft, jira: event.target.value || null })} />
        </label>
        <button type="button" disabled={disabled} onClick={() => save(path + '/move', 'POST', { direction: 'up' })}>Выше</button>
        <button type="button" disabled={disabled} onClick={() => save(path + '/move', 'POST', { direction: 'down' })}>Ниже</button>
        <button type="button" disabled={disabled} onClick={() => save(path + '/duplicate', 'POST', {})}>Копировать</button>
        <button type="button" disabled={disabled} onClick={() => {
          const filled = row.description.trim() || row.jira || dirty ||
            row.slots.some((slot) => nonzero(slot.enteredDays) || slot.manualOverride !== null);
          if (!filled || confirm('Удалить задачу «' + name + '»?')) void save(path, 'DELETE', {}).then((ok) => { if (ok) clear(); });
        }}>Удалить</button>
      </div>
      {error && <p className="error" role="alert" tabIndex={-1} id={form + '-error'}>
        Введите неотрицательное число для позиции {error.slot}.
      </p>}
      <TaskEffortDetails row={row} project={project} filter={filter} openWork={detailWork}
        form={form} disabled={disabled} group={draft.group ?? row.group} drafts={draft.slots}
        onChange={changeSlot} onAuto={(slot) => void auto(slot)} />
    </td></tr>}
  </>;
}

export function EstimateEditor({ project, disabled, save, versionId, onAreaChange }: {
  project: Project; disabled: boolean; save: Save; versionId: string; onAreaChange: () => void;
}) {
  const [scope, setScope] = useState(readScope);
  const [data, setData] = useState<{ key: string; estimate: Estimate }>();
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);
  const [includeExtras, setIncludeExtras] = useState<boolean>();
  const [filter, setFilter] = useState('');
  const [manualOnly, setManualOnly] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, TaskDraft>>({});
  const [reserveDraft, setReserveDraft] = useState<string>();
  const [workDraft, setWorkDraft] = useState(() => new URLSearchParams(location.search).get('work')?.slice(0, 4000));
  const workField = useRef<HTMLInputElement>(null);
  const waitingForTask = useRef<{ group: TaskGroup; previous: Set<string | null> } | null>(null);
  const [focusTask, setFocusTask] = useState<string>();
  const key = scope + ':' + versionId;
  const estimate = data?.key === key ? data.estimate : undefined;
  const current = estimate?.revision === project.revision;

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    const params = new URLSearchParams({ scope });
    if (scope !== 'project' && versionId) params.set('versionId', versionId);
    if (includeExtras !== undefined) params.set('includeExtrasInSchedule', String(includeExtras));
    api<Estimate>('/' + project.id + '/estimate?' + params, 'GET', undefined, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        const waiting = waitingForTask.current;
        if (waiting && result.revision >= project.revision) {
          const added = result.rows.find((row) => row.group === waiting.group && !waiting.previous.has(row.taskId));
          if (added?.taskId) {
            setFocusTask(added.taskId);
            waitingForTask.current = null;
          }
        }
        setData({ key, estimate: result });
      })
      .catch(() => { if (!controller.signal.aborted) setError('Не удалось загрузить расчёт.'); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [project.id, project.revision, scope, versionId, includeExtras, key, retry]);

  useLayoutEffect(() => {
    const field = workField.current;
    if (!loading && field && document.activeElement === field) {
      field.scrollIntoView({ block: 'center', inline: 'nearest' });
    }
  }, [loading]);

  function setArea(nextScope: Scope, nextVersion: string) {
    writeArea(nextScope, nextVersion);
    setScope(nextScope);
    onAreaChange();
    setIncludeExtras(undefined);
  }

  async function add(group: TaskGroup, description = '') {
    waitingForTask.current = { group, previous: new Set(estimate?.rows.map((row) => row.taskId)) };
    setFilter('');
    setManualOnly(false);
    setFocusTask(undefined);
    const saved = await save('/tasks', 'POST', { group, description, explicitPositions: true,
      versionId: scope === 'project' ? null : versionId || null });
    if (!saved) {
      waitingForTask.current = null;
    }
    return saved;
  }

  function clearWorkDraft() {
    const url = new URL(location.href);
    url.searchParams.delete('work');
    url.hash = '';
    history.replaceState(null, '', url.pathname + url.search);
    setWorkDraft(undefined);
    onAreaChange();
  }

  function clearDraft(id: string) {
    setDrafts((existing) => {
      const next = { ...existing };
      delete next[id];
      return next;
    });
  }

  const visible = estimate?.rows.filter((row) => {
    if (row.group === 'reserve' || (row.taskId && drafts[row.taskId])) return true;
    if (manualOnly && !row.slots.some((slot) => slot.manualOverride !== null)) return false;
    return !filter || row.slots.some((slot) => slot.workTypeId === filter &&
      (nonzero(slot.effectiveDays) || nonzero(slot.enteredDays) || slot.manualOverride !== null));
  }) ?? [];
  const editDisabled = disabled || loading || !estimate || estimate.revision < project.revision;
  const developmentTasks = estimate?.rows.filter((row) => row.group === 'functional' &&
    (nonzero(row.totals.byWorkType.backend ?? '0') || nonzero(row.totals.byWorkType.frontend ?? '0'))) ?? [];
  const enabledAutomatic = Object.entries(project.workTypes)
    .filter(([id, work]) => work.automatic && !project.settings.disabledAutoWorkTypes.includes(id));
  const missingProfiles = enabledAutomatic.filter(([id]) =>
    !project.settings.slots.some((slot) => slot.workTypeId === id && slot.enabled) &&
    developmentTasks.some((row) => !row.slots.some((slot) => slot.workTypeId === id)));

  return <section className="panel estimate-panel">
    <h2>Оценка</h2>
    <div className="estimate-filters">
      <label>Область оценки
        <select aria-label="Область оценки" value={scope} onChange={(event) => setArea(event.target.value as Scope, versionId)}>
          {Object.entries(scopes).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
      </label>
      <label>Поставка
        <select aria-label="Поставка" value={versionId}
          onChange={(event) => setArea(scope === 'project' ? 'version_with_shared' : scope, event.target.value)}>
          <DeliveryOptions project={project} />
        </select>
      </label>
      <label>Вид работы
        <select aria-label="Вид работы" value={filter} onChange={(event) => setFilter(event.target.value)}>
          <option value="">Все виды</option>
          {Object.entries(project.workTypes).map(([id, work]) => <option key={id} value={id}>{work.label}</option>)}
        </select>
      </label>
      <label className="check"><input type="checkbox" checked={manualOnly}
        onChange={(event) => setManualOnly(event.target.checked)} /> С ручной заменой</label>
    </div>
    {loading && <p role="status" className="meta">Обновляем расчёт…</p>}
    {error && <p role="alert" className="error">{error} <button onClick={() => setRetry(retry + 1)}>Повторить</button></p>}
    {!loading && estimate && !current && estimate.revision > project.revision &&
      <p className="meta">Расчёт обновлён в другой вкладке. При сохранении будет проверена ревизия проекта.</p>}
    {estimate && <div className="estimate-totals" aria-label="Итоги трудоёмкости">
      <div><span>Весь проект</span><strong>{formatDays(estimate.projectTotals.days)} чел.-дн.</strong></div>
      {scope !== 'project' && <div>
        <span>{scopes[scope]} · {project.versions.find((version) => version.id === versionId)?.name ?? 'Общие работы'}</span>
        <strong>{formatDays(estimate.totals.days)} чел.-дн.</strong>
      </div>}
      <div><span>Объём для плана · {scopes[scope]}</span>
        <strong>{formatDays(estimate.scheduleTotals.days)} чел.-дн.</strong>
        <label className="check"><input type="checkbox" checked={includeExtras ?? estimate.includeExtrasInSchedule}
          onChange={(event) => setIncludeExtras(event.target.checked)} /> Включить допработы в объём плана</label>
      </div>
      {estimate.schedule && <div>
        <span>Срок плана</span>
        <strong>{estimate.schedule.duration === null ? 'Укажите ресурс'
          : formatDays(estimate.schedule.duration) + ' раб. дн.'}</strong>
        <a href={projectUrl(project.id, 'schedule') + areaSearch()}>Открыть команду и сроки</a>
      </div>}
      <details className="direction-totals">
        <summary>Итоги области по видам работ</summary>
        <dl>{Object.entries(project.workTypes).map(([id, work]) =>
          <Fragment key={id}><dt>{work.label}</dt><dd>{formatDays(estimate.totals.byWorkType[id] ?? '0')} чел.-дн.</dd></Fragment>)}</dl>
      </details>
    </div>}
    {developmentTasks.length > 0 && (!enabledAutomatic.length || missingProfiles.length > 0) &&
      <p className="estimate-notice" role="status">
        {!enabledAutomatic.length ? 'Чтобы рассчитать смежные работы, включите нужные виды работ и выберите профили.'
          : 'Выберите профили для авторасчёта: ' + missingProfiles.map(([, work]) => work.label).join(', ') + '.'}
        {' '}<a href={projectUrl(project.id, 'settings') + areaSearch() + '#automatic-positions'}>Позиции исполнителей</a>
      </p>}
    {scope === 'project' && estimate && !estimate.rows.some((row) => row.taskId) &&
      <p className="meta">В оценке пока нет задач.</p>}
    <div className="table-scroll"><table className="estimate-table">
      <thead><tr><th>Описание</th><th>Поставка</th><th>Backend, чел.-дн.</th><th>Frontend, чел.-дн.</th>
        <th>Итого, чел.-дн.</th><th>Действия</th></tr></thead>
      {(Object.entries(groups) as [keyof typeof groups, string][]).map(([group, label]) =>
        <tbody key={group} id={group === 'extra' ? 'extra-work' : undefined}>
          <tr className="task-group"><th colSpan={6} scope="rowgroup">
            <div className="section-heading">{label}
              {group !== 'reserve' && <button type="button" disabled={editDisabled} onClick={() => void add(group)}>Добавить задачу</button>}
            </div>
            {group === 'extra' && <p className="meta">Работы, которые не зависят от объёма функциональных задач.</p>}
            {group === 'preliminary' && <p className="meta">
              Работы до начала разработки. Складываются введённые дни без автоначислений и резерва.
            </p>}
          </th></tr>
          {group === 'extra' && workDraft !== undefined && <tr><td colSpan={6}>
            <form className="inline-form" onSubmit={async (event) => {
              event.preventDefault();
              if (workDraft.trim() && await add('extra', workDraft.trim())) clearWorkDraft();
            }}>
              <label>Описание дополнительной работы
                <input ref={workField} autoFocus value={workDraft} required maxLength={4000}
                  onChange={(event) => setWorkDraft(event.target.value)} />
              </label>
              <button className="primary" disabled={editDisabled || !workDraft.trim()}>Добавить работу</button>
              <button type="button" disabled={disabled} onClick={clearWorkDraft}>Отмена</button>
            </form>
          </td></tr>}
          {visible.filter((row) => row.group === group).map((row) => {
            if (row.taskId && row.group !== 'reserve') {
              const id = row.taskId;
              return <TaskRow key={id} row={{ ...row, taskId: id, group: row.group }} project={project}
                draft={drafts[id] ?? {}} disabled={editDisabled} filter={filter} save={save} focusOnMount={focusTask === id}
                change={(value) => setDrafts((existing) => ({ ...existing, [id]: value }))} clear={() => clearDraft(id)} />;
            }
            return <tr key="reserve"><td colSpan={6}><details>
              <summary>{formatDays(row.totals.days)} чел.-дн. · Расчёт резерва</summary>
              <TaskEffortDetails row={row} project={project} filter={filter} />
            </details></td></tr>;
          })}
          {estimate && !visible.some((row) => row.group === group) &&
            <tr><td className="meta" colSpan={6}>{group === 'reserve' ? 'Резерв вне выбранной области.' : 'Нет задач в этой выборке.'}</td></tr>}
          {estimate && group === 'reserve' && <tr><td colSpan={6}>
            <form className="inline-form reserve-delivery" onSubmit={async (event) => {
              event.preventDefault();
              if (reserveDraft !== undefined &&
                await save('/settings', 'PATCH', { reserveVersionId: reserveDraft || null })) setReserveDraft(undefined);
            }}>
              <label>Поставка резерва
                <select aria-label="Поставка резерва" disabled={editDisabled}
                  value={reserveDraft ?? project.settings.reserveVersionId ?? ''}
                  onChange={(event) => setReserveDraft(event.target.value)}><DeliveryOptions project={project} /></select>
              </label>
              {reserveDraft !== undefined && <>
                <button disabled={editDisabled}>Сохранить поставку</button>
                <span className="subtle">Сохранено в «{project.versions.find((item) =>
                  item.id === project.settings.reserveVersionId)?.name ?? 'Общие работы'}»</span>
              </>}
            </form>
          </td></tr>}
        </tbody>)}
    </table></div>
  </section>;
}
