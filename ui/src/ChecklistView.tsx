// MODULE: ui
// PURPOSE: Редактирует ответы чек-листа и открывает форму ручного добавления работы.
// DEPENDENCIES: api.ts, ProjectView.tsx, EstimateEditor.tsx.
// DO [DB-05, CODE-09]: Показывать незавершённое ограничение и запрашивать комментарий перед сохранением ответа.

import { useEffect, useRef, useState } from 'react';
import { api, projectUrl, type Project } from './api';
import type { Save } from './ProjectView';

interface Answer {
  status: string | null;
  comment: string;
}

interface Item extends Answer {
  groupId: string;
  itemIndex: number;
  label: string;
  incomplete: boolean;
}

interface Checklist {
  revision: number;
  statuses: (string | null)[];
  groups: Record<string, Item[]>;
  unreviewed: number;
  limited: number;
}

const limited = 'Учтено с ограничениями';
const unreviewed = 'Вообще не рассматривалось при оценке';

function ChecklistRow({ item, statuses, disabled, save, estimateUrl }: {
  item: Item; statuses: Checklist['statuses']; disabled: boolean; save: Save; estimateUrl: string;
}) {
  const [draft, setDraft] = useState<Partial<Answer>>({});
  const [submitted, setSubmitted] = useState(false);
  const commentField = useRef<HTMLTextAreaElement>(null);
  const status = draft.status === undefined ? item.status : draft.status;
  const comment = draft.comment ?? item.comment;
  const dirty = status !== item.status || comment !== item.comment;
  const incomplete = dirty ? status === limited && !comment.trim() : item.incomplete;
  const query = new URLSearchParams(location.search);
  query.set('work', item.label.replace(/\s+/g, ' '));

  return <li><form className="checklist-item" noValidate onSubmit={async (event) => {
    event.preventDefault();
    if (incomplete) {
      setSubmitted(true);
      commentField.current?.focus();
      return;
    }
    const path = '/checklist/' + encodeURIComponent(item.groupId) + '/' + item.itemIndex;
    if (dirty && await save(path, 'PATCH', { status, comment })) {
      setDraft({});
      setSubmitted(false);
    }
  }}>
    <h4>{item.label}</h4>
    <div className="checklist-fields">
      <label>Статус
        <select value={status ?? ''} disabled={disabled}
          onChange={(event) => setDraft({ ...draft, status: event.target.value || null })}>
          {statuses.map((option) => <option key={option ?? ''} value={option ?? ''}>{option ?? unreviewed}</option>)}
        </select>
      </label>
      <label>Комментарий{status === limited && ' (обязателен)'}
        <textarea value={comment} disabled={disabled} rows={2} ref={commentField}
          required={status === limited} aria-invalid={submitted && incomplete}
          onChange={(event) => setDraft({ ...draft, comment: event.target.value })} />
      </label>
    </div>
    {incomplete && <p className="error" role={submitted ? 'alert' : undefined}>
      Пункт не завершён. Укажите, с каким ограничением учтена работа.
    </p>}
    <div className="item-actions">
      <button disabled={disabled || !dirty}>Сохранить ответ</button>
      <a href={estimateUrl + '?' + query + '#extra-work'}>Перейти к добавлению работы</a>
    </div>
  </form></li>;
}

export function ChecklistView({ project, disabled, save }: {
  project: Project; disabled: boolean; save: Save;
}) {
  const [data, setData] = useState<Checklist>();
  const [error, setError] = useState(false);
  const [retry, setRetry] = useState(0);
  const loading = (!data || data.revision < project.revision) && !error;

  useEffect(() => {
    const controller = new AbortController();
    setError(false);
    api<Checklist>('/' + project.id + '/checklist', 'GET', undefined, controller.signal)
      .then((result) => { if (!controller.signal.aborted) setData(result); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [project.id, project.revision, retry]);

  return <section className="panel">
    <h2>Проверка оценки</h2>
    {loading && <p className="meta" role="status">Обновляем чек-лист…</p>}
    {error && <p className="error" role="alert">Не удалось загрузить чек-лист.
      {' '}<button onClick={() => setRetry(retry + 1)}>Повторить</button>
    </p>}
    {data && <>
      <div className="estimate-totals" aria-label="Итог проверки">
        <div><span>Не рассмотрено</span><strong>{data.unreviewed}</strong></div>
        <div><span>Учтено с ограничениями</span><strong>{data.limited}</strong></div>
      </div>
      {Object.entries(data.groups).map(([group, items]) => <details className="checklist-group" key={group}>
        <summary>{group}</summary>
        <ul className="clean-list">{items.map((item) => <ChecklistRow key={item.itemIndex} item={item}
          statuses={data.statuses} disabled={disabled || loading || error} save={save}
          estimateUrl={projectUrl(project.id)} />)}</ul>
      </details>)}
    </>}
  </section>;
}
