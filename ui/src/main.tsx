// ANCHOR: ui
// PURPOSE: Открывает список проектов, оценку или настройки по URL.
// DEPENDENCIES: api — данные проекта, команды сохранения и ревизии.
// CRITICAL [SEC-04]: При HTTP 409 предложить перечитать проект, сохранив черновик в форме.

import { createRoot } from 'react-dom/client';
import { ProjectList } from './ProjectList';
import { ProjectView } from './ProjectView';
import './style.css';

const route = /^\/projects\/([\da-f-]+)\/(estimate|settings)\/?$/i.exec(location.pathname);

createRoot(document.getElementById('root')!).render(<>
  <div className="site-bar">
    <a href="/">Калькулятор оценки трудоёмкости</a>
  </div>
  <main>
    {route ? <ProjectView id={route[1]} page={route[2] === 'settings' ? 'settings' : 'estimate'} />
      : location.pathname === '/' ? <ProjectList /> : <p role="alert">Страница не найдена. <a href="/">К проектам</a></p>}
  </main>
</>);
