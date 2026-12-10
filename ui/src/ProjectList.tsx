import { useEffect, useState } from 'react';
import { api, projectUrl, type Project, type ProjectSummary } from './api';

const dateFormat = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'medium', timeStyle: 'short' });
const effortFormat = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });
const priceFormat = new Intl.NumberFormat('ru-RU', {
  style: 'currency', currency: 'RUB', maximumFractionDigits: 2,
});
const percentFormat = new Intl.NumberFormat('ru-RU', { style: 'percent', maximumFractionDigits: 2 });

export function ProjectList() {
  const [rows, setRows] = useState<ProjectSummary[]>([]);
  const [query, setQuery] = useState('');
  const [archive, setArchive] = useState(false);
  const [marginIndex, setMarginIndex] = useState<0 | 1>(0);
  const [showCreate, setShowCreate] = useState(false);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [listError, setListError] = useState('');
  const [createError, setCreateError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ q: query, archived: String(archive) });
    setLoading(true);
    setListError('');
    api<ProjectSummary[]>('?' + params, 'GET', undefined, controller.signal)
      .then(setRows)
      .catch(() => {
        if (!controller.signal.aborted) setListError('Не удалось загрузить список проектов.');
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [query, archive]);

  return <>
    <header className="page-heading">
      <h1>Проекты</h1>
      <button className="primary" onClick={() => setShowCreate(true)} disabled={showCreate}>Новый проект</button>
    </header>
    {showCreate && <form className="panel inline-form" onSubmit={async (event) => {
      event.preventDefault();
      const name = new FormData(event.currentTarget).get('name')?.toString().trim();
      if (!name) {
        setCreateError('Введите название проекта.');
        event.currentTarget.querySelector('input')?.focus();
        return;
      }
      setCreateError('');
      setCreating(true);
      try {
        const project = await api<Project>('', 'POST', { name });
        location.assign(projectUrl(project.id));
      } catch {
        setCreateError('Не удалось создать проект.');
        setCreating(false);
      }
    }}>
      <label>Название проекта<input name="name" required maxLength={200} autoFocus /></label>
      <button className="primary" disabled={creating}>{creating ? 'Создаём…' : 'Создать проект'}</button>
      <button type="button" onClick={() => { setShowCreate(false); setCreateError(''); }} disabled={creating}>Отмена</button>
      {createError && <p role="alert" className="error">{createError}</p>}
    </form>}
    <section className="panel" aria-label="Список проектов">
      <div className="table-controls">
        <div className="segmented" aria-label="Статус проектов">
          <button aria-pressed={!archive} onClick={() => setArchive(false)}>Активные</button>
          <button aria-pressed={archive} onClick={() => setArchive(true)}>Архив</button>
        </div>
        <label className="search">Поиск по названию
          <input type="search" value={query} maxLength={200} onChange={(event) => setQuery(event.target.value)} />
        </label>
        <label>Маржа для цены с НДС
          <select value={marginIndex} onChange={(event) => setMarginIndex(event.target.value === '0' ? 0 : 1)}>
            <option value="0">Маржа 1</option><option value="1">Маржа 2</option>
          </select>
        </label>
      </div>
      {loading ? <p role="status">Загружаем проекты…</p>
        : listError ? <p role="alert" className="error">{listError}</p>
          : rows.length === 0 ? <p className="empty">{query.trim() ? 'Проекты по этому запросу не найдены.' : 'Здесь пока нет проектов.'}</p>
            : <div className="table-scroll"><table>
              <thead><tr><th>Название</th><th>Статус</th><th>Изменён</th><th>Трудоёмкость, чел.-дн.</th><th>Цена с НДС</th></tr></thead>
              <tbody>{rows.map((row) => <tr key={row.id}>
                <th scope="row">
                  <a href={projectUrl(row.id)} target="_blank" rel="noopener">{row.name}</a>
                  <span className="subtle">Откроется в новой вкладке</span>
                </th>
                <td>{row.archived ? 'В архиве' : 'Активный'}</td>
                <td><time dateTime={row.updatedAt}>{dateFormat.format(new Date(row.updatedAt))}</time></td>
                <td>{row.effortDays === null ? '—' : effortFormat.format(Number(row.effortDays))}</td>
                <td>{row.priceWithVat === null ? '—' : priceFormat.format(Number(row.priceWithVat))}
                  <span className="subtle">Маржа {percentFormat.format(Number(row.margins[marginIndex]))}</span>
                </td>
              </tr>)}</tbody>
            </table></div>}
    </section>
  </>;
}
