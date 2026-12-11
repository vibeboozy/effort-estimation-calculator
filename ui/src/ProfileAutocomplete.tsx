// MODULE: ui
// PURPOSE: Выбирает профиль из справочника с поиском и управлением клавиатурой.
// DEPENDENCIES: React, React DOM.

import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties } from 'react';
import { createPortal } from 'react-dom';

const normalize = (value: string) => value.toLocaleLowerCase('ru').replace(/1с/g, '1c');

function popupPlacement(input: HTMLInputElement): CSSProperties | undefined {
  const bounds = input.getBoundingClientRect();
  const { clientWidth, clientHeight } = document.documentElement;
  const container = input.closest('.table-scroll')?.getBoundingClientRect();
  if (!bounds.width || bounds.bottom <= 0 || bounds.top >= clientHeight ||
    (container && (bounds.right <= container.left || bounds.left >= container.right))) return;
  const margin = 8;
  const gap = 4;
  const width = Math.min(Math.max(bounds.width, 240), clientWidth - 2 * margin);
  const below = clientHeight - bounds.bottom - gap - margin;
  const above = bounds.top - gap - margin;
  const aboveInput = below < 192 && above > below;
  return {
    width,
    left: Math.max(margin, Math.min(bounds.left, clientWidth - width - margin)),
    top: aboveInput ? undefined : bounds.bottom + gap,
    bottom: aboveInput ? clientHeight - bounds.top + gap : undefined,
    maxHeight: Math.min(192, aboveInput ? above : below),
  };
}

export function ProfileAutocomplete({ profiles, disabled, label, onSelect }: {
  profiles: string[]; disabled?: boolean; label?: string; onSelect: (profile: string) => void;
}) {
  const id = useId();
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const [highlighted, setHighlighted] = useState(-1);
  const inputRef = useRef<HTMLInputElement>(null);
  const popupRef = useRef<HTMLDivElement>(null);
  const [placement, setPlacement] = useState<CSSProperties>();
  const words = normalize(query).trim().split(/\s+/);
  const matches = profiles.filter((profile) => words.every((word) => normalize(profile).includes(word)));
  const expanded = open && !disabled && profiles.length > 0;
  const active = expanded && matches[highlighted] !== undefined ? id + '-option-' + highlighted : undefined;

  useLayoutEffect(() => {
    if (!expanded) return;
    const position = (event?: Event) => {
      if (event?.target instanceof Node && popupRef.current?.contains(event.target)) return;
      if (inputRef.current) setPlacement(popupPlacement(inputRef.current));
    };
    position();
    window.addEventListener('scroll', position, true);
    window.addEventListener('resize', position);
    return () => {
      window.removeEventListener('scroll', position, true);
      window.removeEventListener('resize', position);
    };
  }, [expanded]);

  useEffect(() => {
    if (active) document.getElementById(active)?.scrollIntoView({ block: 'nearest' });
  }, [active]);

  function close() {
    setOpen(false);
    setHighlighted(-1);
    setQuery('');
  }

  function select(profile: string) {
    onSelect(profile);
    close();
  }

  return <div className="add-profile">
    <label htmlFor={id}>Добавить профиль</label>
    <input ref={inputRef} id={id} role="combobox" aria-autocomplete="list" aria-expanded={expanded}
      aria-label={label}
      aria-controls={expanded ? id + '-options' : undefined} aria-activedescendant={active}
      autoComplete="off" disabled={disabled || !profiles.length} value={query} placeholder="Поиск по профилям"
      onFocus={() => setOpen(true)} onClick={() => setOpen(true)} onBlur={close}
      onChange={(event) => {
        setQuery(event.target.value);
        setHighlighted(-1);
        setOpen(true);
      }}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && expanded) {
          event.preventDefault();
          close();
        }
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
          event.preventDefault();
          setOpen(true);
          if (matches.length) {
            const step = event.key === 'ArrowDown' ? 1 : -1;
            setHighlighted((index) => index < 0 && step < 0 ? matches.length - 1
              : (index + step + matches.length) % matches.length);
          }
        }
        if (event.key === 'Enter' && expanded) {
          event.preventDefault();
          if (matches[highlighted]) select(matches[highlighted]);
          else if (matches.length === 1) select(matches[0]);
        }
      }} />
    {expanded && placement && createPortal(<div ref={popupRef} className="profile-popup" style={placement}>
      <ul className="profile-options" id={id + '-options'} role="listbox" aria-label="Доступные профили" hidden={!matches.length}>
        {matches.map((profile, index) => <li key={profile} role="option" aria-selected={highlighted === index}
          id={id + '-option-' + index} onMouseDown={(event) => event.preventDefault()}
          onClick={() => select(profile)}>{profile}</li>)}
      </ul>
      {!matches.length && <p className="profile-empty" role="status">Профили не найдены.</p>}
    </div>, document.body)}
  </div>;
}
