import { useEffect, useRef, useState } from 'react';
import { ApiError, api, projectUrl, type Delivery, type Project } from './api';
import { SettingsEditor } from './SettingsEditor';

type Save = (path: string, method: 'PATCH' | 'POST', body: object, copy?: boolean) => Promise<boolean>;

function NameForm({ label, saved, action, disabled, save, suggestions }: {
  label: string; saved?: string; action: string; disabled: boolean;
  save: (name: string) => Promise<boolean>; suggestions?: string[];
}) {
  const [draft, setDraft] = useState<string>();
  const [error, setError] = useState('');
  return <form className="inline-form" onSubmit={async (event) => {
    event.preventDefault();
    const name = (draft ?? '').trim();
    if (!name) {
      setError('Введите название.');
      event.currentTarget.querySelector('input')?.focus();
      return;
    }
    setError('');
    if (await save(name)) setDraft(undefined);
  }}>
    <label>{label}
      <input value={draft ?? saved ?? ''} maxLength={200} required disabled={disabled}
        list={suggestions ? 'version-labels' : undefined} onChange={(event) => setDraft(event.target.value)} />
    </label>
    {suggestions && <datalist id="version-labels">
      {suggestions.map((name) => <option key={name} value={name} />)}
    </datalist>}
    <button disabled={disabled || draft === undefined || draft.trim() === saved}>{action}</button>
    {error && <span role="alert" className="error">{error}</span>}
  </form>;
}

function DeliveryRow({ version, disabled, save }: { version: Delivery; disabled: boolean; save: Save }) {
  const path = '/versions/' + version.id;
  return <li className="delivery-row">
    <NameForm label={'Название поставки · ' + version.name} saved={version.name} action="Сохранить название"
      disabled={disabled} save={(name) => save(path, 'PATCH', { name })} />
    <div className="item-actions">
      <span>{version.archived ? 'В архиве' : 'Активная'}</span>
      <button disabled={disabled} onClick={() => save(path, 'PATCH', { archived: !version.archived })}>
        {version.archived ? 'Восстановить поставку' : 'Архивировать поставку'}
      </button>
    </div>
  </li>;
}

export function ProjectView({ id, page }: { id: string; page: 'estimate' | 'settings' }) {
  const [project, setProject] = useState<Project>();
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [conflict, setConflict] = useState<number>();
  const [versionId, setVersionId] = useState(new URLSearchParams(location.search).get('version') ?? '');
  const feedback = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    api<Project>('/' + id, 'GET', undefined, controller.signal).then(setProject).catch((failure) => {
      if (!controller.signal.aborted) setError(failure instanceof ApiError ? failure.message : 'Не удалось открыть проект.');
    });
    return () => controller.abort();
  }, [id]);

  useEffect(() => {
    if (error || conflict !== undefined) feedback.current?.focus();
  }, [error, conflict]);

  if (!project) {
    return <p role={error ? 'alert' : 'status'}>{error || 'Загружаем проект…'}</p>;
  }

  const disabled = busy || conflict !== undefined;
  const save: Save = async (path, method, body, copy = false) => {
    if (disabled) return false;
    setError('');
    setStatus('Сохраняем…');
    setBusy(true);
    try {
      const current = await api<Project>('/' + id + path, method, { ...body, expectedRevision: project.revision });
      if (copy) {
        location.assign(projectUrl(current.id));
      } else {
        setProject(current);
        setStatus('Изменения сохранены.');
      }
      return true;
    } catch (failure) {
      setStatus('');
      if (failure instanceof ApiError && failure.status === 409 && failure.response.currentRevision !== undefined) {
        setConflict(failure.response.currentRevision);
      } else {
        setError(failure instanceof ApiError ? failure.message : 'Не удалось сохранить изменения.');
      }
      return false;
    } finally {
      setBusy(false);
    }
  };

  const reload = async () => {
    setError('');
    setBusy(true);
    try {
      setProject(await api<Project>('/' + id));
      setConflict(undefined);
      setStatus('Актуальные данные загружены. Проверьте черновик перед повторным сохранением.');
    } catch {
      setError('Не удалось перечитать проект.');
    } finally {
      setBusy(false);
    }
  };

  const selectedVersion = project.versions.find((version) => version.id === versionId);
  const suffix = selectedVersion ? '?version=' + selectedVersion.id : '';

  return <>
    <a className="back" href="/">← Проекты</a>
    <header className="page-heading">
      <div>
        <h1>{project.name}</h1>
        <p className="meta">{project.archived ? 'В архиве' : 'Активный проект'} · Ревизия {project.revision}</p>
      </div>
      <div className="item-actions">
        <button disabled={disabled} onClick={() => save('/duplicate', 'POST', {}, true)}>Дублировать проект</button>
        <button disabled={disabled} onClick={() => save('', 'PATCH', { archived: !project.archived })}>
          {project.archived ? 'Восстановить проект' : 'Архивировать проект'}
        </button>
      </div>
    </header>
    <nav className="tabs" aria-label="Разделы проекта">
      <a aria-current={page === 'estimate' ? 'page' : undefined} href={projectUrl(id) + suffix}>Оценка</a>
      <a aria-current={page === 'settings' ? 'page' : undefined} href={projectUrl(id, 'settings') + suffix}>Параметры оценки</a>
    </nav>
    <div className="feedback" ref={feedback} tabIndex={-1}>
      {conflict !== undefined && <div className="conflict">
        <p role="alert">Проект изменён в другой вкладке. На сервере ревизия {conflict}. Введённые значения остаются в форме.</p>
        <button className="primary" disabled={busy} onClick={reload}>Перечитать проект</button>
      </div>}
      {error && <p className="error" role="alert">{error}</p>}
      <p className="save-status" role="status">{status}</p>
    </div>
    {page === 'estimate' ? <section className="panel">
      <div className="section-heading">
        <h2>Оценка</h2>
        <label>Область оценки
          <select value={selectedVersion?.id ?? ''} onChange={(event) => {
            const value = event.target.value;
            setVersionId(value);
            history.replaceState(null, '', projectUrl(id) + (value ? '?version=' + value : ''));
          }}>
            <option value="">Весь проект</option>
            {project.versions.filter((version) => !version.archived || version.id === versionId).map((version) =>
              <option key={version.id} value={version.id}>{version.name}{version.archived && ' (в архиве)'}</option>)}
          </select>
        </label>
      </div>
      <div className="empty">
        {project.effortDays === '0' ? 'В оценке пока нет задач.' : 'Сводка по задачам появится после подключения расчёта.'}
      </div>
    </section> : <div className="stack">
      <section className="panel">
        <h2>Проект</h2>
        <NameForm label="Название проекта" saved={project.name} action="Переименовать проект" disabled={disabled}
          save={(name) => save('', 'PATCH', { name })} />
        <p className="meta">Модель {project.modelVersion}</p>
      </section>
      <section className="panel">
        <h2>Поставки</h2>
        <ul className="clean-list">
          {project.versions.map((version) =>
            <DeliveryRow key={version.id} version={version} disabled={disabled} save={save} />)}
        </ul>
        <NameForm label="Новая поставка" action="Добавить поставку" disabled={disabled}
          suggestions={project.versionLabels.filter((label) => !project.versions.some((version) => version.name === label))}
          save={(name) => save('/versions', 'POST', { name })} />
      </section>
      <SettingsEditor project={project} disabled={disabled} save={(body) => save('/settings', 'PATCH', body)} />
    </div>}
  </>;
}
