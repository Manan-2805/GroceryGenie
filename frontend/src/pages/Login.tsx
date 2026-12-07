import { ArrowRight } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';

import { Brand } from '../components/AppSidebar';

export function Login() {
  const [params] = useSearchParams();
  const error = params.has('error')
    ? 'Google sign-in is unavailable. Try again or browse as a guest.'
    : null;

  return (
    <main className="sign-in">
      <div className="sign-in-copy">
        <Brand to="/" />
        <div className="space-y-4">
          <h1>Groceries made easier.</h1>
          <p className="max-w-sm text-muted">
            Shop the marketplace, manage your storefront, or build your cart with the text and voice
            assistant.
          </p>
        </div>
        {error && (
          <p role="alert" className="text-sm text-[var(--danger)]">
            {error}
          </p>
        )}
        <div className="flex flex-wrap gap-3">
          <a href="/api/v1/auth/google/login" className="btn-primary">
            Sign in with Google <ArrowRight size={16} aria-hidden="true" />
          </a>
          <Link to="/items" className="btn-secondary">
            Browse as a guest
          </Link>
        </div>
      </div>
      <div className="market-hero-image" aria-hidden="true" />
    </main>
  );
}
