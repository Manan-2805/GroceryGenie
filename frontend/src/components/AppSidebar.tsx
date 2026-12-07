import {
  BarChart3,
  Boxes,
  ClipboardList,
  LayoutDashboard,
  Leaf,
  LogOut,
  Menu,
  Moon,
  Package,
  Settings,
  ShoppingBag,
  ShoppingCart,
  Sparkles,
  Sun,
  X,
} from 'lucide-react';
import { useCallback, useRef } from 'react';
import { Link, NavLink } from 'react-router-dom';

import { useUIStore } from '../store/uiStore';

import { LiquidGlass } from './LiquidGlass';

const customer = [
  { to: '/items', label: 'Browse', icon: Package },
  { to: '/cart', label: 'Cart', icon: ShoppingCart },
  { to: '/orders', label: 'Orders', icon: ShoppingBag },
];
const seller = [
  { to: '/seller', label: 'Overview', icon: LayoutDashboard },
  { to: '/inventory', label: 'Inventory', icon: Boxes },
  { to: '/fulfillment', label: 'Fulfillment', icon: ClipboardList },
  { to: '/analysis', label: 'Sales', icon: BarChart3 },
];

type Props = {
  user: { name: string; role: string };
  onLogout: () => void;
};

export function Brand({ to }: { to: string }) {
  return (
    <Link to={to} className="brand">
      <span className="brand-mark">
        <Leaf aria-hidden="true" size={19} />
      </span>
      GroceryGenie
    </Link>
  );
}

export function AppSidebar({ user, onLogout }: Props) {
  const theme = useUIStore((state) => state.theme);
  const toggleTheme = useUIStore((state) => state.toggleTheme);
  const menu = useRef<HTMLDialogElement>(null);
  const isSeller = user.role === 'seller';
  const items = isSeller ? seller : customer;
  const closeMenu = useCallback(() => menu.current?.close(), []);
  function openMenu() {
    menu.current?.showModal();
  }
  function signOut() {
    closeMenu();
    onLogout();
  }
  const modeName = theme === 'light' ? 'Dark mode' : 'Light mode';
  const ThemeIcon = theme === 'light' ? Moon : Sun;

  return (
    <header className="app-header">
      <a href="#main-content" className="skip-link">
        Skip to content
      </a>
      <LiquidGlass className="app-nav">
        <Brand to={isSeller ? '/seller' : '/'} />
        <nav aria-label="Marketplace" className="nav-links">
          {items.map(({ to, label }) => (
            <NavLink key={to} to={to}>
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="nav-actions">
          <NavLink className="assistant-link" to="/agent">
            <Sparkles size={17} aria-hidden="true" />
            <span>Assistant</span>
          </NavLink>
          <button
            className="nav-icon desktop-control"
            onClick={toggleTheme}
            type="button"
            aria-label={modeName}
            title={modeName}
          >
            <ThemeIcon size={18} aria-hidden="true" />
          </button>
          <NavLink
            className="nav-icon desktop-control"
            to="/settings"
            aria-label="Settings"
            title="Settings"
          >
            <Settings size={18} aria-hidden="true" />
          </NavLink>
          <button
            className="nav-icon desktop-control"
            onClick={onLogout}
            type="button"
            aria-label="Sign out"
            title="Sign out"
          >
            <LogOut size={18} aria-hidden="true" />
          </button>
          <button
            className="nav-icon mobile-control"
            onClick={openMenu}
            type="button"
            aria-label="Open menu"
            aria-haspopup="dialog"
          >
            <Menu size={22} aria-hidden="true" />
          </button>
        </div>
      </LiquidGlass>
      <dialog ref={menu} className="navigation-dialog" aria-labelledby="marketplace-menu">
        <div className="flex items-center justify-between gap-4 px-2">
          <div>
            <h2 id="marketplace-menu" className="font-semibold">
              {user.name}
            </h2>
            <p className="text-sm text-muted capitalize">{user.role}</p>
          </div>
          <button className="nav-icon" onClick={closeMenu} type="button" aria-label="Close menu">
            <X aria-hidden="true" size={20} />
          </button>
        </div>
        <nav aria-label="Mobile marketplace" className="grid gap-1">
          {[...items, { to: '/settings', label: 'Settings', icon: Settings }].map(
            ({ to, label, icon: Icon }) => (
              <NavLink className="menu-item" key={to} to={to} onClick={closeMenu}>
                <Icon size={19} aria-hidden="true" />
                {label}
              </NavLink>
            )
          )}
          <button className="menu-item" onClick={toggleTheme} type="button">
            <ThemeIcon size={19} aria-hidden="true" />
            {modeName}
          </button>
          <button className="menu-item" id="logout-btn" onClick={signOut} type="button">
            <LogOut size={19} aria-hidden="true" />
            Sign out
          </button>
        </nav>
      </dialog>
    </header>
  );
}
