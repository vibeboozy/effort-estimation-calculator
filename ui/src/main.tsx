// ANCHOR: ui
// PURPOSE: Открывает список проектов, оценку, настройки, сроки, прогноз, бюджет и чек-лист по URL.
// DEPENDENCIES: ProjectList.tsx, ProjectView.tsx, style.css.

import { createRoot } from 'react-dom/client';
import { ProjectList } from './ProjectList';
import { ProjectView, type ProjectPage } from './ProjectView';
import './style.css';

const route = /^\/projects\/([\da-f-]+)\/(estimate|settings|schedule|forecast|budget|checklist)\/?$/i.exec(location.pathname);

createRoot(document.getElementById('root')!).render(<>
  <div className="site-bar">
    <a href="/">Калькулятор оценки трудоёмкости</a>
  </div>
  <main>
    {route ? <ProjectView id={route[1]} page={route[2].toLowerCase() as ProjectPage} />
      : location.pathname === '/' ? <ProjectList /> : <p role="alert">Страница не найдена. <a href="/">К проектам</a></p>}
  </main>
</>);
