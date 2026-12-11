// MODULE: ui
// PURPOSE: Предоставляет экранам проекта текущую поставку, ревизию и общий механизм сохранения.
// DEPENDENCIES: api.ts, navigation.ts, компоненты экранов проекта.
// CRITICAL [SEC-04]: При HTTP 409 предложить перечитать проект, сохранив черновик в форме.

import { Fragment, memo, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { ApiError, api, projectUrl, type Delivery, type Project } from './api';
import { EstimateEditor } from './EstimateEditor';
import { SettingsEditor } from './SettingsEditor';
import { PlanningView } from './PlanningView';
import { BudgetView } from './BudgetView';
import { ChecklistView } from './ChecklistView';
import { ProjectDestination, projectTabs, readProjectRoute } from './navigation';
import { areaSearch } from './projectArea';

export type Save = (path: string, method: 'PATCH' | 'POST' | 'DELETE', body: object, copy?: boolean) => Promise<boolean>;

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

export const ProjectView = memo(function ProjectView({ id, navigate }: {
  id: string; navigate: (href: string) => void;
}) {
  const [project, setProject] = useState<Project>();
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [conflict, setConflict] = useState<number>();
  const feedback = useRef<HTMLDivElement>(null);
  const saving = useRef(false);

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
    if (disabled || saving.current) return false;
    saving.current = true;
    setError('');
    setStatus('Сохраняем…');
    setBusy(true);
    try {
      const current = await api<Project>('/' + id + path, method, { ...body, expectedRevision: project.revision });
      if (copy) {
        if (readProjectRoute(location.pathname)?.id === id) navigate(projectUrl(current.id));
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
      saving.current = false;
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
    <ProjectSections id={id} project={project} disabled={disabled} save={save}>
      <div className="feedback" ref={feedback} tabIndex={-1}>
        {conflict !== undefined && <div className="conflict">
          <p role="alert">Проект изменён в другой вкладке. На сервере ревизия {conflict}. Введённые значения остаются в форме.</p>
          <button className="primary" disabled={busy} onClick={reload}>Перечитать проект</button>
        </div>}
        {error && <p className="error" role="alert">{error}</p>}
        <p className="save-status" role="status">{status}</p>
      </div>
    </ProjectSections>
  </>;
});

function ProjectSections({ id, project, disabled, save, children }: {
  id: string; project: Project; disabled: boolean; save: Save; children: ReactNode;
}) {
  const { page, url } = useContext(ProjectDestination)!;
  const [area, setArea] = useState<{ url: URL; search: string }>();
  const search = area?.url === url ? area.search : url.search;

  useLayoutEffect(() => {
    if (!url.hash) return;
    const target = document.getElementById(url.hash.slice(1));
    if (target instanceof HTMLDetailsElement) {
      target.open = true;
      target.querySelector('summary')?.focus({ preventScroll: true });
    }
    target?.scrollIntoView();
  }, [url]);

  const versionId = new URLSearchParams(search).get('version');
  const selectedVersion = project.versions.find((version) => version.id === versionId);
  const suffix = areaSearch(search);
  const updateArea = () => setArea({ url, search: location.search });

  return <>
    <nav className="tabs" aria-label="Разделы проекта">
      {projectTabs.map(([key, label]) =>
        <a key={key} aria-current={page === key ? 'page' : undefined} href={projectUrl(id, key) + suffix}>{label}</a>)}
    </nav>
    {children}
    <Fragment key={url.href}>{page === 'estimate' ? <EstimateEditor project={project} disabled={disabled} save={save}
      versionId={selectedVersion?.id ?? ''} onAreaChange={updateArea} /> : page === 'settings' ? <div className="stack">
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
    </div> : page === 'budget' ? <BudgetView project={project} disabled={disabled} save={save}
      versionId={selectedVersion?.id ?? ''} onAreaChange={updateArea} />
    : page === 'checklist' ? <ChecklistView project={project} disabled={disabled} save={save} />
    : <PlanningView page={page} project={project} disabled={disabled} save={save}
      versionId={selectedVersion?.id ?? ''} onAreaChange={updateArea} />}
    </Fragment>
  </>;
}
