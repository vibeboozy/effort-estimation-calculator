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
