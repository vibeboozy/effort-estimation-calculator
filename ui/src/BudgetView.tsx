// MODULE: ui
// PURPOSE: Показывает статьи бюджета для двух марж и редактирует расходы и годы поддержки.
// DEPENDENCIES: api.ts, ProjectView.tsx, projectArea.tsx.
// DO [CODE-08, CODE-10]: Отмечать справочную поддержку поставок и указывать профили с отсутствующей ставкой.

import { Fragment, useEffect, useState } from 'react';
import { api, decimal, formatDays, formatMoney, formatPercent, projectUrl, type Budget,
  type BudgetArticle, type Estimate, type Expense, type Price, type Project, type Scope } from './api';
import { DeliveryOptions, readScope, scopes, writeArea } from './projectArea';
import type { Save } from './ProjectView';

const articleLabels: Record<BudgetArticle['id'], string> = {
  labor: 'Работы с резервом', warranty: 'Гарантия', sla: 'SLA', expenses: 'Внешние расходы',
};

function PriceCells({ price }: { price: Price | null }) {
  return <><td>{formatMoney(price?.net ?? null)}</td><td>{formatMoney(price?.vat ?? null)}</td>
    <td>{formatMoney(price?.gross ?? null)}</td></>;
}

function Offer({ budget }: { budget: Budget }) {
  return <div className="table-scroll"><table>
    <thead>
      <tr><th rowSpan={2}>Статья</th><th rowSpan={2}>Чел.-дн.</th><th rowSpan={2}>Себестоимость</th>
        <th rowSpan={2}>Ставка НДС</th>
        {budget.margins.map((margin, index) =>
          <th key={index} scope="colgroup" colSpan={3}>Маржа {formatPercent(margin)}</th>)}
      </tr>
      <tr><th>Без НДС</th><th>НДС</th><th>С НДС</th><th>Без НДС</th><th>НДС</th><th>С НДС</th></tr>
    </thead>
    <tbody>{budget.articles.map((article) => <tr key={article.id}>
      <th scope="row">{articleLabels[article.id]}{!article.included && <span className="subtle">Справочно</span>}</th>
      <td>{article.days === null ? '—' : formatDays(article.days)}</td>
      <td>{formatMoney(article.cost)}</td><td>{formatPercent(article.vatRate)}</td>
      <PriceCells price={article.prices[0]} /><PriceCells price={article.prices[1]} />
    </tr>)}</tbody>
    <tfoot><tr><th scope="row">Итого по предложению</th><td /><td>{formatMoney(budget.totalCost)}</td><td />
      <PriceCells price={budget.totals[0]} /><PriceCells price={budget.totals[1]} />
    </tr></tfoot>
  </table></div>;
}

type YearField = 'warrantyYears' | 'slaYears';
const yearFields: [YearField, string][] = [['warrantyYears', 'Годы гарантии'], ['slaYears', 'Годы SLA']];

function SupportEditor({ budget, path, disabled, save }: {
  budget: Budget; path: string; disabled: boolean; save: Save;
}) {
  const [draft, setDraft] = useState<Partial<Record<YearField, string>>>({});
  return <form className="inline-form" onSubmit={async (event) => {
    event.preventDefault();
    const body = Object.fromEntries(Object.entries(draft).map(([field, value]) => [field, Number(value)]));
    if (await save(path, 'PATCH', body)) setDraft({});
  }}>
    {yearFields.map(([field, label]) => <label key={field}>{label}
      <input type="number" min="0" max="2147483647" step="1" required disabled={disabled}
        value={draft[field] ?? budget[field]} onChange={(event) => setDraft({ ...draft, [field]: event.target.value })} />
    </label>)}
    <button disabled={disabled || !Object.keys(draft).length}>Сохранить годы поддержки</button>
  </form>;
}

const emptyExpense = { subject: '', owner: '', quantity: '1', unitCost: '', comment: '' };
type ExpenseField = keyof typeof emptyExpense;
const expenseFields: [ExpenseField, string][] = [
  ['subject', 'Предмет'], ['owner', 'Ответственный'], ['quantity', 'Количество'], ['unitCost', 'Цена единицы, ₽'],
];

function ExpenseForm({ expense, disabled, save }: { expense?: Expense; disabled: boolean; save: Save }) {
  const [draft, setDraft] = useState<Partial<typeof emptyExpense>>({});
  const saved = expense ?? emptyExpense;
  const values = { ...saved, ...draft };
  const path = '/expenses' + (expense ? '/' + expense.id : '');
  const edit = (field: ExpenseField, value: string) => setDraft({ ...draft, [field]: value });
  return <form className="stack" onSubmit={async (event) => {
    event.preventDefault();
    const subject = event.currentTarget.elements.namedItem('subject') as HTMLInputElement;
    if (!values.subject.trim()) {
      subject.setCustomValidity('Введите предмет расхода.');
      subject.reportValidity();
      return;
    }
    const fields = expense ? draft : values;
    const body = {
      subject: fields.subject, owner: fields.owner, comment: fields.comment,
      quantity: fields.quantity === undefined ? undefined : decimal(fields.quantity),
      unitCost: fields.unitCost === undefined ? undefined : decimal(fields.unitCost),
    };
    if (await save(path, expense ? 'PATCH' : 'POST', body)) setDraft({});
  }}>
    <div className="field-grid">
      {expenseFields.map(([field, label]) => {
        const numeric = field === 'quantity' || field === 'unitCost';
        return <label key={field}>{label}
          <input name={field} required={field !== 'owner'} maxLength={field === 'subject' ? 200 : undefined}
            inputMode={numeric ? 'decimal' : undefined}
            pattern={numeric ? '(?:[+]?[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)(?:[eE](?:[+]|-)?[0-9]+)?' : undefined}
            disabled={disabled} value={values[field]} onChange={(event) => {
              event.target.setCustomValidity('');
              edit(field, event.target.value);
            }} />
        </label>;
      })}
    </div>
    <label>Комментарий<textarea value={values.comment} disabled={disabled}
      onChange={(event) => edit('comment', event.target.value)} /></label>
    <div className="item-actions">
      <button disabled={disabled || Boolean(expense && !Object.keys(draft).length)}>
        {expense ? 'Сохранить расход' : 'Добавить расход'}
      </button>
      {expense && <button type="button" disabled={disabled} onClick={() => {
        if (window.confirm('Удалить расход «' + expense.subject + '»?')) void save(path, 'DELETE', {});
      }}>Удалить расход</button>}
    </div>
  </form>;
}

function CostBreakdown({ project, budget }: { project: Project; budget: Budget }) {
  const workTypes = Object.entries(project.workTypes);
  return <details>
    <summary>Себестоимость работ по позициям · {formatMoney(budget.laborCost)}</summary>
    <p>Дневная ставка равна часовой ставке за {budget.hoursPerDay} ч. Гарантия — {formatPercent(budget.warrantyCoefficient)}
      {' '}от объёма работ в год. SLA — {formatPercent(budget.slaCoefficient)} от годового объёма гарантии.</p>
    <div className="table-scroll"><table>
      <thead><tr><th>Позиция</th><th>Ставка за день</th>
        <th>Работы, чел.-дн.</th><th>Себестоимость работ</th><th>Гарантия, чел.-дн.</th><th>Себестоимость гарантии</th>
        <th>SLA, чел.-дн.</th><th>Себестоимость SLA</th></tr></thead>
      <tbody>{workTypes.map(([id, type]) => {
        const slots = budget.slots.filter((slot) => slot.workTypeId === id);
        return <Fragment key={id}>
          <tr><th colSpan={8}>{type.label}</th></tr>
          {slots.map((slot) => <tr key={slot.slotId}>
            <th scope="row">{slot.grade}<span className="subtle">{slot.slotId}</span></th>
            <td>{formatMoney(slot.dailyRate)}</td>
            {([slot.labor, slot.warranty, slot.sla]).map((line, index) => <Fragment key={index}>
              <td>{formatDays(line.days)}</td><td>{formatMoney(line.cost)}</td>
            </Fragment>)}
          </tr>)}
        </Fragment>;
      })}</tbody>
    </table></div>
  </details>;
}

export function BudgetView({ project, versionId, onAreaChange, disabled, save }: {
  project: Project; versionId: string; onAreaChange: () => void; disabled: boolean; save: Save;
}) {
  const [scope, setScope] = useState(readScope);
  const area = new URLSearchParams({ scope });
  if (scope !== 'project' && versionId) area.set('versionId', versionId);
  const query = area.toString();
  const [result, setResult] = useState<{ query: string; data: Estimate }>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [retry, setRetry] = useState(0);
  const data = result?.query === query ? result.data : undefined;

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(false);
    api<Estimate>('/' + project.id + '/estimate?' + query, 'GET', undefined, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setResult({ query, data }); })
      .catch(() => { if (!controller.signal.aborted) setError(true); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [project.id, project.revision, query, retry]);

  function setArea(nextScope: Scope, nextVersion: string) {
    writeArea(nextScope, nextVersion);
    setScope(nextScope);
    onAreaChange();
  }

  const budget = data?.budget;
  const editingDisabled = disabled || loading || error || !data || data.revision < project.revision;
  const settings = projectUrl(project.id, 'settings') + location.search;
  const teamPath = '/teams/' + scope + (scope !== 'project' && versionId ? '?versionId=' + versionId : '');
  return <div className="stack">
    <section className="panel stack">
      <h2>Бюджет</h2>
      <div className="estimate-filters">
        <label>Область бюджета<select value={scope} disabled={disabled}
          onChange={(event) => setArea(event.target.value as Scope, versionId)}>
          {Object.entries(scopes).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select></label>
        {scope !== 'project' && <label>Поставка<select value={versionId} disabled={disabled}
          onChange={(event) => setArea(scope, event.target.value)}><DeliveryOptions project={project} /></select></label>}
      </div>
      <a href={settings + '#commercial-settings'}>Изменить маржи и ставки НДС</a>
      {loading && <p role="status">Обновляем бюджет…</p>}
      {error && <p className="error" role="alert">Не удалось загрузить бюджет.
        {' '}<button onClick={() => setRetry(retry + 1)}>Повторить</button></p>}
      {budget && <>
        {budget.missingRateProfiles.length > 0 && <p className="error" role="alert">Цена недоступна.
          Укажите часовую ставку для профилей {budget.missingRateProfiles.map((id) => {
            const rate = project.settings.rates.find((item) => item.profileId === id);
            return rate ? rate.grade + ' (' + id + ')' : id;
          }).join(', ')}. <a href={settings + '#rate-settings'}>Настроить ставки</a></p>}
        <Offer budget={budget} />
        <SupportEditor key={query} budget={budget} path={teamPath} disabled={editingDisabled} save={save} />
        <CostBreakdown project={project} budget={budget} />
        <details><summary>Правила расчёта</summary>
          <ul>{Object.values(budget.rules).map((rule) =>
            <li key={rule.ruleId}><code>{rule.jsonPointer}</code> · {rule.modelVersion}</li>)}</ul>
        </details>
      </>}
    </section>
    {budget && scope === 'project' && <section className="panel stack">
      <h2>Внешние расходы</h2>
      {budget.expenses.map((expense) => <details key={expense.id}>
        <summary>{expense.subject} · {formatMoney(expense.cost)}</summary>
        <ExpenseForm expense={expense} disabled={editingDisabled} save={save} />
      </details>)}
      <ExpenseForm disabled={editingDisabled} save={save} />
    </section>}
  </div>;
}
