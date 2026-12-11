// MODULE: ui
// PURPOSE: Хранит выбор области и поставки в URL и формирует варианты поставок.
// DEPENDENCIES: api.ts, History API браузера.

import type { Project, Scope } from './api';

export const scopes: Record<Scope, string> = {
  project: 'Весь проект', version_with_shared: 'Версия с общими', version_only: 'Только версия',
};

export function areaSearch(search = location.search) {
  const params = new URLSearchParams(search);
  params.delete('work');
  return params.size ? '?' + params : '';
}

export function readScope(): Scope {
  const query = new URLSearchParams(location.search);
  const value = query.get('scope');
  return value === 'project' || value === 'version_with_shared' || value === 'version_only'
    ? value : query.has('version') ? 'version_with_shared' : 'project';
}

export function writeArea(scope: Scope, version: string) {
  const params = new URLSearchParams(location.search);
  params.set('scope', scope);
  if (version) params.set('version', version);
  else params.delete('version');
  history.replaceState(null, '', location.pathname + '?' + params);
}

export function DeliveryOptions({ project }: { project: Project }) {
  return <>
    <option value="">Общие работы</option>
    {project.versions.map((version) =>
      <option key={version.id} value={version.id}>{version.name}{version.archived && ' (в архиве)'}</option>)}
  </>;
}
