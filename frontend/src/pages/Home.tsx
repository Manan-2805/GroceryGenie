import { useQuery } from '@tanstack/react-query';
import { ArrowRight, Sparkles } from 'lucide-react';
import { Link } from 'react-router-dom';

import { ProductImage } from '../components/ProductImage';
import { productService } from '../services/api';

export function Home() {
  const featured = useQuery({
    queryKey: ['market-featured'],
    queryFn: ({ signal }) =>
      productService.list(
        undefined,
        true,
        1,
        6,
        undefined,
        undefined,
        undefined,
        true,
        undefined,
        undefined,
        undefined,
        signal
      ),
    staleTime: 60_000,
  });

  return (
    <div className="space-y-10">
      <section className="market-hero">
        <div className="market-hero-copy">
          <h1>
            Stock up on
            <br className="hidden sm:block" /> everyday favourites.
          </h1>
          <p>
            Browse groceries from marketplace sellers, or ask GroceryGenie to help build your cart
            by text or voice.
          </p>
          <div className="flex flex-wrap gap-2">
            <Link to="/items" className="btn-primary">
              Browse groceries <ArrowRight size={16} aria-hidden="true" />
            </Link>
            <Link to="/agent" className="btn-secondary">
              <Sparkles size={16} aria-hidden="true" /> Ask GroceryGenie
            </Link>
          </div>
        </div>
        <div className="market-hero-image" aria-hidden="true" />
      </section>
      <section className="space-y-4" aria-labelledby="featured-heading">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-2xl font-semibold" id="featured-heading">
            Featured groceries
          </h2>
          <Link className="text-sm font-semibold text-accent hover:underline" to="/items">
            View all products
          </Link>
        </div>
        {featured.isPending ? (
          <p role="status">Loading groceries…</p>
        ) : featured.isError ? (
          <div role="alert" className="surface-card p-4">
            Featured groceries could not be loaded.{' '}
            <button type="button" className="btn-secondary" onClick={() => void featured.refetch()}>
              Retry
            </button>
          </div>
        ) : featured.data.items.length ? (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {featured.data.items.map((product) => (
              <Link
                to={`/items/${product.id}`}
                key={product.id}
                className="surface-card product-tile"
              >
                <ProductImage src={product.image_url} className="aspect-[5/4]" />
                <div className="grid gap-1 p-3">
                  <h3 className="font-semibold">{product.name}</h3>
                  <p className="text-sm text-muted">
                    {[product.brand, product.package].filter(Boolean).join(' · ')}
                  </p>
                  <p className="font-semibold text-accent">₹{product.price.toFixed(2)}</p>
                </div>
              </Link>
            ))}
          </div>
        ) : (
          <p className="surface-card p-4">
            Featured groceries will appear here when sellers list them.
          </p>
        )}
      </section>
    </div>
  );
}
