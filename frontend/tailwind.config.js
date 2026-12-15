/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  darkMode: ['class', '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        'on-accent': 'var(--on-accent)',
        surface: 'var(--surface)',
        accent: {
          DEFAULT: 'var(--accent)',
          hover: 'var(--accent-hover)',
          bg: 'var(--accent-bg)',
          border: 'var(--accent-border)',
        },
        border: 'var(--border)',
        heading: 'var(--text-h)',
        muted: 'var(--text)',
        app: 'var(--bg)',
      },
      fontFamily: { sans: ["var(--sans)"] },
    },
  },
  plugins: [],
};
