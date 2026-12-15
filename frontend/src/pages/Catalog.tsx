import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Search, Star } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';

import { ProductImage } from '../components/ProductImage';
import { productService } from '../services/api';

const categories = ['Dairy & Eggs', 'Produce', 'Pantry', 'Bakery', 'Beverages', 'Frozen', 'Snacks'];
const sorting: Record<string, readonly [string, string]> = {
  default: ['', 'asc'],
  cheapest: ['price', 'asc'],
  highest: ['price', 'desc'],
  name: ['name', 'asc'],
  rating: ['avg_rating', 'desc'],
  popular: ['sold_count', 'desc'],
};

export function Catalog() {
  const [params, setParams] = useSearchParams();
  const search = params.get('q') ?? '';
  const [draft, setDraft] = useState(search);
  const category = params.get('category') ?? '';
  const minimum = params.get('min') ?? '';
  const maximum = params.get('max') ?? '';
  const rating = params.get('rating') ?? '';
  const inStock = params.get('stock') === '1';
  const sort = params.get('sort') ?? 'default';
  const [sortBy, sortDir]: readonly [string, string] = (Object.hasOwn(sorting, sort)
    ? sorting[sort]
    : undefined) ?? ['', 'asc'];
  const page = Math.min(10000, Math.max(1, Number.parseInt(params.get('page') ?? '1', 10) || 1));
  useEffect(() => setDraft(search), [search]);
  useEffect(() => {
    if (draft.trim() === search) return;
    const timeout = window.setTimeout(() => {
      setParams(
        (old) => {
          const next = new URLSearchParams(old);
          if (draft.trim()) next.set('q', draft.trim());
          else next.delete('q');
          next.delete('page');
          return next;
        },
        { replace: true }
      );
    }, 300);
    return () => window.clearTimeout(timeout);
  }, [draft, search, setParams]);

  function filter(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== 'page') next.delete('page');
    setParams(next, { replace: key !== 'page' });
  }

  const invalidPrice =
    [minimum, maximum].some(
      (value) => value !== '' && (!Number.isFinite(Number(value)) || Number(value) < 0)
    ) ||
    (minimum !== '' && maximum !== '' && Number(minimum) > Number(maximum));
  const query = useQuery({
    queryKey: ['catalog', category, search, minimum, maximum, rating, inStock, sort, page],
    queryFn: ({ signal }) =>
      productService.list(
        category || undefined,
        undefined,
        page,
        20,
        minimum ? Number(minimum) : undefined,
        maximum ? Number(maximum) : undefined,
        rating.length ? Number(rating) : undefined,
        inStock,
        search || undefined,
        sortBy.length > 0 ? sortBy : undefined,
        sortDir,
        signal
      ),
    enabled: !invalidPrice,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });
  const products = query.data?.items ?? [];

  return (
    <section className="space-y-5">
      <header>
        <h1 className="text-4xl font-medium">Catalog</h1>
        <p className="mt-1 text-muted">Search the marketplace or browse by category.</p>
      </header>
      <div className="surface-panel p-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <label className="grid gap-1 text-sm font-semibold">
          Search products
          <span className="relative">
            <Search
              size={17}
              aria-hidden="true"
              className="pointer-events-none absolute top-3 left-3 text-muted"
            />
            <input
              className="field-input h-10 w-full pl-9 pr-2"
              type="search"
              list="suggested-products"
              placeholder="Try milk or brown rice"
              value={draft}
              maxLength={160}
              onChange={(event) => setDraft(event.target.value)}
            />
          </span>
          <datalist id="suggested-products">
            {search &&
              [...new Set(products.map((product) => product.name))]
                .slice(0, 7)
                .map((name) => <option key={name} value={name} />)}
          </datalist>
        </label>
        <label className="grid gap-1 text-sm font-semibold">
          Category
          <select
            className="field-input h-10 px-2"
            value={category}
            onChange={(event) => filter('category', event.target.value)}
          >
            <option value="">All categories</option>
            {categories.map((item) => (
              <option key={item}>{item}</option>
            ))}
          </select>
        </label>
        <label className="grid gap-1 text-sm font-semibold">
          Sort
          <select
            className="field-input h-10 px-2"
            value={sort}
            onChange={(event) =>
              filter('sort', event.target.value === 'default' ? '' : event.target.value)
            }
          >
            <option value="default">Relevance</option>
            <option value="cheapest">Price, low to high</option>
            <option value="highest">Price, high to low</option>
            <option value="name">Name, A to Z</option>
            <option value="rating">Highest rated</option>
            <option value="popular">Most popular</option>
          </select>
        </label>
        <details className="self-end">
          <summary className="flex min-h-10 cursor-pointer items-center rounded-lg bg-app px-3 text-sm font-semibold">
            More filters
          </summary>
          <div className="mt-3 grid grid-cols-2 gap-2">
            <label className="text-sm">
              Min ₹
              <input
                className="field-input mt-1 h-9 w-full px-2"
                type="number"
                min="0"
                step="0.01"
                value={minimum}
                onChange={(event) => filter('min', event.target.value)}
              />
            </label>
            <label className="text-sm">
              Max ₹
              <input
                className="field-input mt-1 h-9 w-full px-2"
                type="number"
                min="0"
                step="0.01"
                value={maximum}
                onChange={(event) => filter('max', event.target.value)}
              />
            </label>
            <label className="col-span-2 flex items-center justify-between gap-2 text-sm">
              Minimum rating
              <select
                className="field-input h-9 px-2"
                value={rating}
                onChange={(event) => filter('rating', event.target.value)}
              >
                <option value="">Any</option>
                {[1, 2, 3, 4, 5].map((value) => (
                  <option key={value}>{value}</option>
                ))}
              </select>
            </label>
            <label className="col-span-2 flex min-h-8 items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={inStock}
                onChange={(event) => filter('stock', event.target.checked ? '1' : '')}
              />{' '}
              In stock only
            </label>
          </div>
        </details>
      </div>
      {invalidPrice ? (
        <p role="alert" className="surface-card p-4 text-[var(--danger)]">
          Enter a valid price range.
        </p>
      ) : query.isError ? (
        <p role="alert" className="surface-card p-4">
          Catalog could not load.{' '}
          <button className="btn-secondary" type="button" onClick={() => void query.refetch()}>
            Retry
          </button>
        </p>
      ) : query.isPending ? (
        <div role="status" className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <span className="sr-only">Loading groceries</span>
          {[1, 2, 3, 4].map((item) => (
            <div key={item} className="surface-card h-56 bg-accent-bg" />
          ))}
        </div>
      ) : products.length ? (
        <div
          className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4"
          aria-busy={query.isFetching}
        >
          {products.map((product) => (
            <Link
              key={product.id}
              to={`/items/${product.id}`}
              className="surface-card product-tile"
            >
              <ProductImage src={product.image_url} className="aspect-[5/4]" />
              <div className="p-3 grid gap-1">
                <p className="text-xs text-muted">{product.category}</p>
                <h2 className="font-semibold">{product.name}</h2>
                <p className="text-sm text-muted">{product.package}</p>
                <p className="flex flex-wrap justify-between gap-1">
                  <span className="font-semibold text-accent">₹{product.price.toFixed(2)}</span>
                  {product.avg_rating > 0 && (
                    <span
                      className="inline-flex items-center gap-1 text-sm"
                      aria-label={`${product.avg_rating.toFixed(1)} out of 5 stars`}
                    >
                      <Star size={14} aria-hidden="true" />
                      {product.avg_rating.toFixed(1)}
                    </span>
                  )}
                </p>
                <p className="text-xs text-muted">
                  {product.stock > 0 ? `${product.stock} in stock` : 'Out of stock'}
                </p>
              </div>
            </Link>
          ))}
        </div>
      ) : (
        <p className="surface-card p-6 text-muted">No products match these filters.</p>
      )}
      {!invalidPrice && (query.data?.pages ?? 0) > 1 && (
        <nav
          aria-label="Catalog pages"
          className="flex flex-wrap items-center justify-center gap-3"
        >
          <button
            type="button"
            className="btn-secondary"
            disabled={page <= 1 || query.isPlaceholderData}
            onClick={() => filter('page', String(page - 1))}
          >
            Previous
          </button>
          <span className="text-sm">
            Page {page} of {query.data?.pages}
          </span>
          <button
            type="button"
            className="btn-secondary"
            disabled={page >= (query.data?.pages ?? 1) || query.isPlaceholderData}
            onClick={() => filter('page', String(page + 1))}
          >
            Next
          </button>
        </nav>
      )}
    </section>
  );
}
