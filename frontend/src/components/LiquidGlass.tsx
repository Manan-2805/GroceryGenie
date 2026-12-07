import { useEffect, useId, useRef, useState, type CSSProperties, type ReactNode } from 'react';

type Lens = { width: number; height: number; map: string };
const RADIUS = 20;
const BEVEL = 15;
const STRENGTH = 38;

// The red and green channels encode horizontal and vertical offset along the rounded rim.
function displacement(width: number, height: number): Lens | null {
  const canvas = document.createElement('canvas');
  canvas.width = Math.ceil(width / 2);
  canvas.height = Math.ceil(height / 2);
  const context = canvas.getContext('2d');
  if (context === null || width < BEVEL * 2 || height < BEVEL * 2) return null;
  const pixels = context.createImageData(canvas.width, canvas.height);
  const radius = Math.min(RADIUS, height / 2, width / 2);
  for (let row = 0; row < canvas.height; row++) {
    for (let column = 0; column < canvas.width; column++) {
      const x = ((column + 0.5) * width) / canvas.width - width / 2;
      const y = ((row + 0.5) * height) / canvas.height - height / 2;
      const dx = Math.abs(x) - (width / 2 - radius);
      const dy = Math.abs(y) - (height / 2 - radius);
      const edgeX = Math.max(dx, 0);
      const edgeY = Math.max(dy, 0);
      const length = Math.hypot(edgeX, edgeY);
      const distance = radius - length - Math.min(Math.max(dx, dy), 0);
      const depth = Math.max(0, Math.min(1, distance / BEVEL));
      const shift = Math.sin(Math.PI * depth) ** 1.3 * 90;
      const nx = length ? (edgeX / length) * Math.sign(x) : 0;
      const ny = length ? (edgeY / length) * Math.sign(y) : 0;
      const offset = (row * canvas.width + column) * 4;
      pixels.data[offset] = 128 - shift * nx;
      pixels.data[offset + 1] = 128 - shift * ny;
      pixels.data[offset + 2] = 128;
      pixels.data[offset + 3] = 255;
    }
  }
  context.putImageData(pixels, 0, 0);
  return { width, height, map: canvas.toDataURL() };
}

export function LiquidGlass({
  children,
  className = '',
}: {
  children: ReactNode;
  className?: string;
}) {
  const id = `lens-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`;
  const surface = useRef<HTMLDivElement>(null);
  const [lens, setLens] = useState<Lens | null>(null);

  useEffect(() => {
    const element = surface.current;
    // SVG backdrop displacement is exercised by the Chromium visual test.
    // Other engines use the frosted tier.
    if (
      !element ||
      !CSS.supports('backdrop-filter', 'url("#lens")') ||
      !/Chrome\//.test(navigator.userAgent)
    )
      return;
    const preference = window.matchMedia(
      '(prefers-reduced-transparency: reduce), (prefers-contrast: more), (forced-colors: active)'
    );
    function update() {
      if (!element) return;
      const { offsetWidth, offsetHeight } = element;
      setLens(
        preference.matches || offsetWidth > 1500 || offsetHeight > 150
          ? null
          : displacement(offsetWidth, offsetHeight)
      );
    }
    const observer = new ResizeObserver(update);
    observer.observe(element);
    preference.addEventListener('change', update);
    return () => {
      observer.disconnect();
      preference.removeEventListener('change', update);
    };
  }, []);

  return (
    <div
      ref={surface}
      className={`liquid-glass ${className}`}
      data-material={lens ? 'refractive' : 'frosted'}
      style={lens ? ({ '--backdrop-lens': `url("#${id}")` } as CSSProperties) : undefined}
    >
      {lens && (
        <svg aria-hidden="true" width="0" height="0" className="pointer-events-none absolute">
          <defs>
            <filter
              id={id}
              x={0}
              y={0}
              width={lens.width}
              height={lens.height}
              filterUnits="userSpaceOnUse"
              primitiveUnits="userSpaceOnUse"
              colorInterpolationFilters="sRGB"
            >
              <feImage
                href={lens.map}
                x={0}
                y={0}
                width={lens.width}
                height={lens.height}
                result="rim"
              />
              <feDisplacementMap
                in="SourceGraphic"
                in2="rim"
                scale={STRENGTH}
                xChannelSelector="R"
                yChannelSelector="G"
              />
            </filter>
          </defs>
        </svg>
      )}
      {children}
    </div>
  );
}
