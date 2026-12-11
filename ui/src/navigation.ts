// MODULE: ui
// PURPOSE: Описывает маршруты проекта и передаёт адрес разделу после навигации.

import { createContext } from 'react';

export const projectTabs = [
  ['estimate', 'Оценка'], ['settings', 'Параметры оценки'], ['schedule', 'Команда и сроки'],
  ['forecast', 'Прогноз'], ['budget', 'Бюджет'], ['checklist', 'Чек-лист'],
] as const;
type ProjectPage = typeof projectTabs[number][0];

export function readProjectRoute(pathname: string) {
  const match = /^\/projects\/([\da-f-]+)\/([^/]+)\/?$/i.exec(pathname);
  if (!match) return;
  const page = projectTabs.find(([key]) => key === match[2].toLowerCase())?.[0];
  if (page) return { id: match[1].toLowerCase(), page };
}

export const ProjectDestination = createContext<{ page: ProjectPage; url: URL } | null>(null);
