import { NavLink } from 'react-router-dom';

import { useSession } from '../auth/use-session';
import type { UserRole } from '../api/types';
import brasaoPCDF from '../design-system/assets/20-brasao_PCDF.png';

interface NavItem {
  label: string;
  to: string;
  allowed: ReadonlyArray<UserRole>;
}

const ALL_ROLES: ReadonlyArray<UserRole> = [
  'INVESTIGATOR',
  'SUPERVISOR',
  'ADMINISTRATOR',
];

const NAV_ITEMS: ReadonlyArray<NavItem> = [
  { label: 'Nova Busca', to: '/searches/new', allowed: ALL_ROLES },
  { label: 'Minhas Buscas', to: '/searches', allowed: ALL_ROLES },
  { label: 'Inquéritos', to: '/inquiries', allowed: ALL_ROLES },
  { label: 'Dossiês', to: '/dossiers', allowed: ALL_ROLES },
  {
    label: 'Audit Log',
    to: '/audit-log',
    allowed: ['SUPERVISOR', 'ADMINISTRATOR'],
  },
  {
    label: 'Gerenciar Usuários',
    to: '/admin/users',
    allowed: ['ADMINISTRATOR'],
  },
  {
    label: 'Saúde dos Scrapers',
    to: '/admin/scrapers',
    allowed: ['ADMINISTRATOR'],
  },
];

export function Sidebar() {
  const { user } = useSession();
  if (!user) {
    return null;
  }
  const visibleItems = NAV_ITEMS.filter((item) =>
    item.allowed.includes(user.role),
  );
  return (
    <aside className="app-sidebar" aria-label="Navegação principal">
      <div className="app-sidebar__brand">
        <img src={brasaoPCDF} alt="Brasão PCDF" className="app-sidebar__logo" />
        <p className="app-sidebar__eyebrow">DIFRAUDES · CORF / PCDF</p>
        <p className="app-sidebar__user">{user.name}</p>
        <p className="app-sidebar__role">{user.role}</p>
      </div>
      <nav className="app-sidebar__nav">
        <ul className="app-sidebar__list">
          {visibleItems.map((item) => (
            <li key={item.to}>
              <NavLink
                to={item.to}
                end={item.to === '/'}
                className={({ isActive }) =>
                  isActive
                    ? 'app-sidebar__link app-sidebar__link--active'
                    : 'app-sidebar__link'
                }
              >
                {item.label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
    </aside>
  );
}
