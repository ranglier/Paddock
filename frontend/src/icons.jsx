// Pictogrammes dessinés pour Paddock (traits simples, 24 x 24, couleur du texte). Aucun n'est tiré du jeu.
// Décoratifs par défaut (aria-hidden) : le libellé voisin porte le sens.
const PATHS = {
  home: 'M3 11l9-7 9 7M5 10v10h5v-6h4v6h5V10',
  flag: 'M5 21V4M5 4h11l-2 4 2 4H5',
  list: 'M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01',
  book: 'M4 5a2 2 0 012-2h13v16H6a2 2 0 00-2 2zM4 5v16M8 7h7',
  note: 'M5 3h10l4 4v14H5zM14 3v5h5M8 12h8M8 16h6',
  more: 'M5 12h.01M12 12h.01M19 12h.01',
  search: 'M11 4a7 7 0 100 14 7 7 0 000-14zM16.5 16.5L21 21',
  upload: 'M12 16V4M7 9l5-5 5 5M5 20h14',
  star: 'M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z',
  pin: 'M9 4h6l-1 5 3 3H7l3-3zM12 12v8',
  dots: 'M12 5h.01M12 12h.01M12 19h.01',
  close: 'M6 6l12 12M18 6L6 18',
  filter: 'M4 5h16l-6 8v6l-4-2v-4z',
  sort: 'M7 4v16M4 17l3 3 3-3M17 20V4M14 7l3-3 3 3',
  link: 'M10 14a4 4 0 005.7 0l3-3a4 4 0 00-5.7-5.7l-1 1M14 10a4 4 0 00-5.7 0l-3 3a4 4 0 005.7 5.7l1-1',
  plug: 'M9 3v5M15 3v5M6 8h12v3a6 6 0 01-12 0zM12 17v4',
  shield: 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z',
  docs: 'M7 3h7l5 5v13H7zM14 3v5h5M3 7v14h11',
  palette: 'M12 3a9 9 0 100 18c1 0 1.5-.7 1.5-1.5S13 18 13 17a2 2 0 012-2h2a4 4 0 004-4c0-4.4-4-8-9-8z'
    + 'M7.5 11h.01M10 7h.01M15 7h.01',
  compare: 'M8 3v18M16 3v18M3 8h5M16 16h5',
  grid: 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
  up: 'M12 20V5M6 11l6-6 6 6',
  down: 'M12 4v15M6 13l6 6 6-6',
  user: 'M12 12a4 4 0 100-8 4 4 0 000 8zM4 21a8 8 0 0116 0',
};

export function Icon({ name, title }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"
      strokeLinejoin="round" aria-hidden={title ? undefined : 'true'} role={title ? 'img' : undefined}
      focusable="false">
      {title && <title>{title}</title>}
      <path d={PATHS[name] || PATHS.dots} />
    </svg>
  );
}
