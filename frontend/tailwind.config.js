/** @type {import('tailwindcss').Config} */
module.exports = {
    darkMode: ["class"],
    content: [
    "./src/**/*.{js,jsx,ts,tsx}",
    "./public/index.html"
  ],
  theme: {
    extend: {
      fontFamily: {
        serif: ['"Playfair Display"', 'Georgia', 'serif'],
        sans: ['Manrope', '-apple-system', 'BlinkMacSystemFont', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'monospace'],
      },
      colors: {
        nex: {
          bg: '#0B0F19',
          bg2: '#121A2A',
          surface: '#0F172A',
          border: '#334155',
          silver: '#E2E8F0',
          chrome: '#94A3B8',
          navy: '#0A192F',
          // NDS-1 deep-navy backdrop
          deep: '#050B17',
          deep2: '#07101F',
          card: '#FFFFFF',
          ink: '#0A192F',
          hairline: 'rgba(10,25,47,0.08)',
          gold: '#D4AF37',
          goldbright: '#F4CE5C',
          violet: '#7C5CFF',
          red: '#DC2626',
          green: '#22C55E',
          muted: '#64748B',
        },
        // Palette lifted from the /demo v2 HTML export.  Kept as its own
        // namespace so it never conflicts with the `nex` operator-console
        // tokens above.
        navy: {
          950: '#070b14',
          900: '#0c1322',
          850: '#111a2e',
          800: '#17233b',
          700: '#233352',
        },
        brand: {
          cyan:    '#06b6d4',
          emerald: '#10b981',
          amber:   '#f59e0b',
          rose:    '#f43f5e',
          purple:  '#a855f7',
          blue:    '#3b82f6',
          indigo:  '#6366f1',
        },
        border: 'hsl(var(--border))',
        input: 'hsl(var(--input))',
        ring: 'hsl(var(--ring))',
        background: 'hsl(var(--background))',
        foreground: 'hsl(var(--foreground))',
        card: {
          DEFAULT: 'hsl(var(--card))',
          foreground: 'hsl(var(--card-foreground))'
        },
        popover: {
          DEFAULT: 'hsl(var(--popover))',
          foreground: 'hsl(var(--popover-foreground))'
        },
        primary: {
          DEFAULT: 'hsl(var(--primary))',
          foreground: 'hsl(var(--primary-foreground))'
        },
        secondary: {
          DEFAULT: 'hsl(var(--secondary))',
          foreground: 'hsl(var(--secondary-foreground))'
        },
        muted: {
          DEFAULT: 'hsl(var(--muted))',
          foreground: 'hsl(var(--muted-foreground))'
        },
        accent: {
          DEFAULT: 'hsl(var(--accent))',
          foreground: 'hsl(var(--accent-foreground))'
        },
        destructive: {
          DEFAULT: 'hsl(var(--destructive))',
          foreground: 'hsl(var(--destructive-foreground))'
        },
      },
      borderRadius: {
        lg: 'var(--radius)',
        md: 'calc(var(--radius) - 2px)',
        sm: 'calc(var(--radius) - 4px)'
      },
      backgroundImage: {
        'blueprint': "linear-gradient(rgba(148,163,184,0.06) 1px, transparent 1px), linear-gradient(90deg, rgba(148,163,184,0.06) 1px, transparent 1px)",
        'radial-gold': 'radial-gradient(circle at 50% 0%, rgba(212,175,55,0.15), transparent 60%)',
      },
      backgroundSize: {
        'grid': '48px 48px',
      },
      keyframes: {
        'accordion-down': { from: { height: '0' }, to: { height: 'var(--radix-accordion-content-height)' } },
        'accordion-up': { from: { height: 'var(--radix-accordion-content-height)' }, to: { height: '0' } },
        'ticker': { '0%': { transform: 'translateX(0)' }, '100%': { transform: 'translateX(-50%)' } },
        'pulse-gold': { '0%,100%': { opacity: '1' }, '50%': { opacity: '0.4' } },
        'scan': { '0%': { transform: 'translateY(0)' }, '100%': { transform: 'translateY(100%)' } },
      },
      animation: {
        'accordion-down': 'accordion-down 0.2s ease-out',
        'accordion-up': 'accordion-up 0.2s ease-out',
        'ticker': 'ticker 40s linear infinite',
        'pulse-gold': 'pulse-gold 2s ease-in-out infinite',
        'scan': 'scan 4s linear infinite',
      }
    }
  },
  plugins: [require("tailwindcss-animate")],
};
