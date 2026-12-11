// ANCHOR: ui
// PURPOSE: Открывает список проектов, оценку, настройки, сроки, прогноз, бюджет и чек-лист по URL.
// DEPENDENCIES: ProjectList.tsx, ProjectView.tsx, navigation.ts, style.css.

import { useCallback, useEffect, useLayoutEffect, useState, type MouseEvent } from 'react';
import { createRoot } from 'react-dom/client';
import { ProjectList } from './ProjectList';
import { ProjectView } from './ProjectView';
import { ProjectDestination, readProjectRoute } from './navigation';
import './style.css';

function App() {
  const [{ url, scrollToTop }, setDestination] = useState(() => ({ url: new URL(location.href), scrollToTop: false }));
  const route = readProjectRoute(url.pathname);

  useEffect(() => {
    function restoreDestination() {
      setDestination({ url: new URL(location.href), scrollToTop: false });
    }

    window.addEventListener('popstate', restoreDestination);
    return () => window.removeEventListener('popstate', restoreDestination);
  }, []);

  useLayoutEffect(() => {
    if (scrollToTop) window.scrollTo(0, 0);
  }, [url, scrollToTop]);

  const navigate = useCallback((href: string) => {
    const url = new URL(href, location.href);
    if (url.href !== location.href) history.pushState(null, '', url.href);
    else if (!url.hash) return;
    setDestination({ url, scrollToTop: !url.hash });
  }, []);

  function openLink(event: MouseEvent<HTMLDivElement>) {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const link = event.target instanceof Element ? event.target.closest('a[href]') : null;
    if (!(link instanceof HTMLAnchorElement) || link.hasAttribute('download') ||
      (link.target && link.target.toLowerCase() !== '_self')) return;
    const target = new URL(link.href);
    if (target.origin !== location.origin || (target.pathname !== '/' && !readProjectRoute(target.pathname))) return;
    event.preventDefault();
    navigate(target.href);
  }

  return <div onClick={openLink}>
    <div className="site-bar">
      <a href="/">Калькулятор оценки трудоёмкости</a>
    </div>
    <main>
      {route ? <ProjectDestination.Provider value={{ page: route.page, url }}>
        <ProjectView key={route.id} id={route.id} navigate={navigate} />
      </ProjectDestination.Provider> : url.pathname === '/'
        ? <ProjectList navigate={navigate} /> : <p role="alert">Страница не найдена. <a href="/">К проектам</a></p>}
    </main>
  </div>;
}

createRoot(document.getElementById('root')!).render(<App />);
