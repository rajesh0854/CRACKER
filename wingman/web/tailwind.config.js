/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        runner: {
          bg: '#090d16',
          card: '#111827',
          accent: '#10b981',
          text: '#f3f4f6',
        },
        wingman: {
          bg: '#0b0f19',
          panel: '#151c2c',
          border: '#1f293d',
        }
      },
      animation: {
        'pulse-fast': 'pulse 1s cubic-bezier(0.4, 0, 0.6, 1) infinite',
        'flash-red': 'flashRed 1.2s infinite',
        'flash-yellow': 'flashYellow 1.2s infinite',
        'flash-green': 'flashGreen 1.2s infinite',
      },
      keyframes: {
        flashRed: {
          '0%, 100%': { backgroundColor: 'rgba(239, 68, 68, 0.2)', borderColor: '#ef4444' },
          '50%': { backgroundColor: 'rgba(239, 68, 68, 0.75)', borderColor: '#f87171' },
        },
        flashYellow: {
          '0%, 100%': { backgroundColor: 'rgba(234, 179, 8, 0.2)', borderColor: '#eab308' },
          '50%': { backgroundColor: 'rgba(234, 179, 8, 0.75)', borderColor: '#fde047' },
        },
        flashGreen: {
          '0%, 100%': { backgroundColor: 'rgba(34, 197, 94, 0.2)', borderColor: '#22c55e' },
          '50%': { backgroundColor: 'rgba(34, 197, 94, 0.75)', borderColor: '#4ade80' },
        },
      }
    },
  },
  plugins: [],
};
