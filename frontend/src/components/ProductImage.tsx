import { Package } from 'lucide-react';
import { useState } from 'react';

export function ProductImage({
  src,
  className = '',
  eager = false,
}: {
  src: string | null | undefined;
  className?: string;
  eager?: boolean;
}) {
  const [failed, setFailed] = useState<string | null>(null);
  return (
    <span className={`product-image ${className}`} aria-hidden="true">
      {typeof src === 'string' && src.length > 0 && src !== failed ? (
        <img
          src={src}
          alt=""
          loading={eager ? 'eager' : 'lazy'}
          decoding="async"
          referrerPolicy="no-referrer"
          onError={() => setFailed(src)}
        />
      ) : (
        <Package />
      )}
    </span>
  );
}
