// ANCHOR: ui
// PURPOSE: Открывает список проектов, оценку, настройки, сроки, прогноз и бюджет по URL.
// DEPENDENCIES: api — данные проекта, команды сохранения и ревизии.
// CRITICAL [SEC-04]: При HTTP 409 предложить перечитать проект, сохранив черновик в форме.

import { createRoot } from 'react-dom/client';
import { ProjectList } from './ProjectList';
import { ProjectView, type ProjectPage } from './ProjectView';
import './style.css';

const route = /^\/projects\/([\da-f-]+)\/(estimate|settings|schedule|forecast|budget)\/?$/i.exec(location.pathname);

createRoot(document.getElementById('root')!).render(<>
  <div className="site-bar">
    <a href="/">Калькулятор оценки трудоёмкости</a>
  </div>
  <main>
    {route ? <ProjectView id={route[1]} page={route[2].toLowerCase() as ProjectPage} />
      : location.pathname === '/' ? <ProjectList /> : <p role="alert">Страница не найдена. <a href="/">К проектам</a></p>}
  </main>
</>);
