import React from 'react';
import { useTheme } from '../context/ThemeContext';
import { Sun, Moon } from 'lucide-react';

interface ThemeToggleProps {
  className?: string;
  showLabel?: boolean;
}

export const ThemeToggle: React.FC<ThemeToggleProps> = ({ className = '', showLabel = false }) => {
  const { resolvedTheme, toggleTheme } = useTheme();

  return (
    <button
      onClick={toggleTheme}
      type="button"
      className={`relative inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs font-medium transition-all duration-150 focus:outline-none focus:ring-2 focus:ring-emerald-500/40 ${
        resolvedTheme === 'dark'
          ? 'bg-slate-900/80 border-slate-700/80 text-slate-300 hover:text-white hover:border-slate-600 hover:bg-slate-800'
          : 'bg-white border-slate-200 text-slate-700 hover:text-slate-900 hover:border-slate-300 hover:bg-slate-50 shadow-sm'
      } ${className}`}
      title={`Switch to ${resolvedTheme === 'dark' ? 'Light' : 'Dark'} mode`}
      aria-label="Toggle color theme"
    >
      {resolvedTheme === 'dark' ? (
        <>
          <Sun className="w-3.5 h-3.5 text-amber-400 transition-transform hover:rotate-45" />
          {showLabel && <span>Light</span>}
        </>
      ) : (
        <>
          <Moon className="w-3.5 h-3.5 text-indigo-600 transition-transform hover:-rotate-12" />
          {showLabel && <span>Dark</span>}
        </>
      )}
    </button>
  );
};
