// MODULE: ui
// PURPOSE: Показывает расшифровку задачи и редактирует дни и ручные замены по позициям.
// DEPENDENCIES: api.ts.
// CRITICAL [DB-02, CODE-09]: Различать ручной ноль и «Авто», показывать принятое значение вместе с расчётом.

import { formatDays, type EffortRow, type Project, type SlotEffort } from './api';

export interface SlotDraft {
  enteredDays?: string;
  manualOverride?: string | null;
}

const bases: Record<string, string> = {
  development: 'Разработка',
  effective_frontend: 'Принятые дни Frontend',
  effective_specification: 'Принятые дни ТЗ',
  'backend_slot_1 + frontend_slot_1': 'Первые позиции Backend и Frontend',
  'sum(other_effective_work_types)': 'Принятые дни прочих работ',
  main_slot_days: 'Принятые дни позиции по основным работам',
  development_risk: 'Резерв Backend и Frontend',
  non_management_risk: 'Резерв по работам без управления',
};

export const daysPattern = '[0-9]+([.,][0-9]*)?|[.,][0-9]+';

function Calculation({ slot }: { slot: SlotEffort }) {
  const flagApplies = ['split_enabled', 'full_per_enabled', 'risk_manual_qa_slot', 'risk_management_slot_4']
    .includes(slot.rule.ruleId);
  return <>
    {slot.basis !== null && slot.basisDays !== null && slot.coefficient !== null
      ? <span>{bases[slot.basis] ?? slot.basis} {formatDays(slot.basisDays)} чел.-дн.
        {' × '}{slot.coefficient.replace('.', ',')}{flagApplies && !slot.enabled && ' × 0'}
        {slot.divisor !== null && ' / ' + slot.divisor}</span>
      : <span>Введено {formatDays(slot.enteredDays)} чел.-дн.</span>}
    <span className="subtle">
      {slot.rule.modelVersion} · <code>{slot.rule.jsonPointer}</code>
      {slot.manualOverride !== null && <> · <code>{slot.acceptanceRule.jsonPointer}</code></>}
    </span>
  </>;
}

export function TaskEffortDetails({ row, project, filter, openWork, form, disabled, drafts, onChange, onAuto }: {
  row: EffortRow; project: Project; filter: string; form?: string; disabled?: boolean;
  openWork?: string;
  drafts?: Record<string, SlotDraft>; onChange?: (slot: string, value: SlotDraft) => void;
  onAuto?: (slot: SlotEffort) => void;
}) {
  const slots = new Map(project.settings.slots.map((slot) => [slot.slotId, slot]));
  const rates = new Map(project.settings.rates.map((rate) => [rate.profileId, rate]));
  return <div className="effort-breakdown">
    {row.taskId && <p className="meta">ID задачи <code>{row.taskId}</code></p>}
    {Object.entries(project.workTypes).filter(([id]) => !filter || id === filter || id === openWork).map(([id, work]) =>
      <details className="work-details" key={id} open={filter === id || openWork === id || undefined} id={form && form + '-' + id}>
        <summary>{work.label} · {formatDays(row.totals.byWorkType[id] ?? '0')} чел.-дн.</summary>
        <div className="table-scroll"><table className="slot-table">
          <thead><tr><th>Позиция</th><th>Расчёт</th><th>Принято, чел.-дн.</th>{form && <th>Ввод, чел.-дн.</th>}</tr></thead>
          <tbody>{row.slots.filter((slot) => slot.workTypeId === id).map((slot) => {
            const profile = slots.get(slot.slotId)?.profileId ?? slot.slotId;
            const grade = rates.get(profile)?.grade ?? profile;
            const draft = drafts?.[slot.slotId];
            const manual = draft?.manualOverride !== undefined ? draft.manualOverride : slot.manualOverride;
            const entered = draft?.enteredDays ?? slot.enteredDays;
            const direct = slot.rule.ruleId === 'manual';
            return <tr key={slot.slotId}>
              <th scope="row">{profile}<span className="subtle">{grade} · <code>{slot.slotId}</code>
                {' · '}{slot.enabled ? 'Включена' : 'Выключена'}</span></th>
              <td><Calculation slot={slot} /><span className="subtle">Расчётное {formatDays(slot.calculatedDays)} чел.-дн.</span></td>
              <td>{formatDays(slot.effectiveDays)}
                {row.taskId && <span className="subtle">{slot.manualOverride === null
                  ? direct ? 'Прямой ввод' : 'Авто' : 'Вручную · ' + slot.manualOverride.replace('.', ',')}</span>}
              </td>
              {form && <td>
                {direct && <label>Дни
                  <input id={form + '-entered-' + slot.slotId} aria-label={'Дни · ' + slot.slotId}
                    form={form} inputMode="decimal" pattern={daysPattern}
                    value={entered} disabled={disabled}
                    onChange={(event) => onChange?.(slot.slotId, { enteredDays: event.target.value })} />
                </label>}
                {(!direct || manual !== null) && <label>Ручная замена
                  <input id={form + '-manual-' + slot.slotId} aria-label={'Ручная замена · ' + slot.slotId}
                    form={form} inputMode="decimal"
                    placeholder="Авто" pattern={daysPattern} value={manual ?? ''} disabled={disabled}
                    onChange={(event) => onChange?.(slot.slotId, { manualOverride: event.target.value || null })} />
                </label>}
                {manual !== null && <button type="button" disabled={disabled} onClick={() => onAuto?.(slot)}>Авто</button>}
              </td>}
            </tr>;
          })}</tbody>
        </table></div>
      </details>)}
  </div>;
}
