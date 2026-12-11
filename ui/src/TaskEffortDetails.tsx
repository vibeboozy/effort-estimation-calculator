// MODULE: ui
// PURPOSE: Показывает расшифровку задачи и редактирует дни и ручные замены по позициям.
// DEPENDENCIES: api.ts.
// CRITICAL [DB-02, CODE-09]: Различать ручной ноль и «Авто», показывать принятое значение вместе с расчётом.

import { formatDays, type EffortRow, type Project, type SlotEffort, type TaskGroup } from './api';
import { ProfileAutocomplete } from './ProfileAutocomplete';

export interface SlotDraft {
  enteredDays?: string;
  manualOverride?: string | null;
  profileId?: string | null;
  workTypeId?: string;
  autoCalculate?: boolean;
  deleted?: boolean;
}

const bases: Record<string, string> = {
  development: 'Разработка',
  development_leads: 'Принятые дни Lead Backend и Frontend',
  effective_frontend: 'Принятые дни Frontend',
  effective_specification: 'Принятые дни ТЗ',
  'backend_slot_1 + frontend_slot_1': 'Первые позиции Backend и Frontend',
  'sum(other_effective_work_types)': 'Принятые дни прочих работ',
  main_slot_days: 'Принятые дни позиции по функциональным задачам',
  development_risk: 'Резерв Backend и Frontend',
  non_management_risk: 'Резерв по работам без управления',
};

export const daysPattern = '[0-9]+([.,][0-9]*)?|[.,][0-9]+';

function Calculation({ slot }: { slot: SlotEffort }) {
  const flagApplies = ['split_enabled', 'full_per_enabled', 'risk_manual_qa_slot', 'risk_management_slot_4']
    .includes(slot.rule.ruleId);
  const excluded = flagApplies && !slot.enabled ||
    slot.rule.ruleId === 'all_slots_divide_by_enabled' && slot.divisor === null;
  return <>
    {slot.basis !== null && slot.basisDays !== null && slot.coefficient !== null
      ? <span>{bases[slot.basis] ?? slot.basis} {formatDays(slot.basisDays)} чел.-дн.
        {' × '}{slot.coefficient.replace('.', ',')}{excluded && ' × 0'}
        {slot.divisor !== null && ' / ' + slot.divisor}</span>
      : <span>Введено {formatDays(slot.enteredDays)} чел.-дн.</span>}
    <span className="subtle">
      {slot.rule.modelVersion} · <code>{slot.rule.jsonPointer}</code>
      {slot.manualOverride !== null && <> · <code>{slot.acceptanceRule.jsonPointer}</code></>}
    </span>
  </>;
}

export function TaskEffortDetails({ row, project, filter, openWork, form, disabled, group, drafts, onChange, onAuto }: {
  row: EffortRow; project: Project; filter: string; form?: string; disabled?: boolean;
  group?: TaskGroup; openWork?: string;
  drafts?: Record<string, SlotDraft>; onChange?: (slot: string, value: SlotDraft) => void;
  onAuto?: (slot: SlotEffort) => void;
}) {
  const known = new Set(row.slots.map((slot) => slot.slotId));
  return <div className="effort-breakdown">
    {row.taskId && <p className="meta">ID задачи <code>{row.taskId}</code></p>}
    {Object.entries(project.workTypes).filter(([id]) => !filter || id === filter || id === openWork).map(([id, work]) => {
      const positions: { slotId: string; profile: string; saved?: SlotEffort }[] = row.slots
        .filter((slot) => slot.workTypeId === id && !drafts?.[slot.slotId]?.deleted)
        .map((slot) => ({ slotId: slot.slotId, profile: slot.profileId, saved: slot }));
      for (const [slotId, draft] of Object.entries(drafts ?? {})) {
        if (draft.workTypeId === id && draft.profileId && !draft.deleted && !known.has(slotId)) {
          positions.push({ slotId, profile: draft.profileId });
        }
      }
      const occupied = new Set(positions.filter((position) => !position.saved?.projectDefault)
        .map((position) => position.profile));
      const available = project.settings.rates.map((rate) => rate.profileId).filter((profile) => !occupied.has(profile));
      const mayCalculate = work.automatic && (group ?? row.group) === 'functional';
      const hasLocalDraft = positions.some((position) => !position.saved?.projectDefault);
      const shownPositions = hasLocalDraft ? positions.filter((position) => !position.saved?.projectDefault) : positions;
      return <details className="work-details" key={id} open={filter === id || openWork === id || undefined} id={form && form + '-' + id}>
        <summary>{work.label} · {formatDays(row.totals.byWorkType[id] ?? '0')} чел.-дн.</summary>
        {form && mayCalculate && project.settings.disabledAutoWorkTypes.includes(id) &&
          <p className="meta">Авторасчёт этого направления отключён в параметрах проекта.</p>}
        {shownPositions.length > 0 && <div className="table-scroll"><table className="slot-table">
          <thead><tr><th>Позиция</th><th>Расчёт</th><th>Принято, чел.-дн.</th>{form && <th>Ввод, чел.-дн.</th>}</tr></thead>
          <tbody>{shownPositions.map(({ slotId, profile, saved }) => {
            const draft = drafts?.[slotId];
            const manual = draft?.manualOverride === undefined ? saved?.manualOverride ?? null : draft.manualOverride;
            const entered = draft?.enteredDays ?? saved?.enteredDays ?? '';
            const automatic = mayCalculate && (draft?.autoCalculate ??
              (row.explicitPositions ? saved?.autoCalculate : saved?.enabled) ?? false);
            const identifiers = !saved || saved.custom ? { workTypeId: id, profileId: profile } : {};
            const update = (patch: SlotDraft) => onChange?.(slotId, { ...identifiers, ...patch });
            const fieldId = form + '-' + (automatic ? 'manual' : 'entered') + '-' + encodeURIComponent(slotId);
            return <tr key={JSON.stringify([slotId, profile, saved?.rule.ruleId])}>
              <th scope="row">{profile}
                {form && mayCalculate && !saved?.projectDefault && <label className="check position-auto">
                  <input type="checkbox" checked={automatic} disabled={disabled}
                    onChange={(event) => update({ autoCalculate: event.target.checked, manualOverride: null })} />
                  Участвует в авторасчёте
                </label>}
              </th>
              <td>{saved ? <>
                <Calculation slot={saved} /><span className="subtle">Расчётное {formatDays(saved.calculatedDays)} чел.-дн.</span>
              </> : automatic ? 'Авто' : 'Прямой ввод'}</td>
              <td>{saved ? formatDays(saved.effectiveDays) : '—'}</td>
              {form && (saved?.projectDefault ? <td>Из параметров проекта</td> : <td>
                <label>{automatic ? 'Ручная замена' : 'Дни'}
                  <input id={fieldId} aria-label={(automatic ? 'Ручная замена · ' : 'Дни · ') + profile}
                    form={form} inputMode="decimal" pattern={daysPattern} disabled={disabled}
                    placeholder={automatic ? 'Авто' : undefined}
                    value={automatic ? manual ?? '' : manual ?? entered}
                    onChange={(event) => update(automatic
                      ? { manualOverride: event.target.value || null }
                      : { enteredDays: event.target.value, manualOverride: null })} />
                </label>
                {automatic && manual !== null && <button type="button" disabled={disabled}
                  onClick={() => saved && !row.explicitPositions ? onAuto?.(saved) : update({ manualOverride: null })}>Авто</button>}
                <button type="button" disabled={disabled}
                  aria-label={'Удалить позицию · ' + profile} onClick={() => update({ deleted: true })}>Удалить</button>
              </td>)}
            </tr>;
          })}</tbody>
        </table></div>}
        {form && <>
          {mayCalculate && <p className="meta">Профили задачи заменяют позиции из параметров проекта для этого направления.</p>}
          <ProfileAutocomplete profiles={available} disabled={disabled} onSelect={(profileId) => {
            onChange?.('custom:' + id + ':' + profileId, {
              workTypeId: id, profileId, enteredDays: '', manualOverride: null, autoCalculate: false, deleted: false,
            });
          }} />
        </>}
      </details>;
    })}
  </div>;
}
