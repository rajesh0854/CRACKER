import React, { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { SignalType, CustomSignal } from '../../types';
import { getSignalStyling } from '../../lib/signals';
import { 
  OctagonAlert, 
  HelpCircle, 
  RotateCcw, 
  Gauge, 
  CheckCheck,
  Send,
  Zap,
  Plus,
  X
} from 'lucide-react';

interface TacticalSignalsBarProps {
  onTriggerSignal: (type: SignalType, customNote?: string) => void;
  lastSentSignal: SignalType | null;
}

export const TacticalSignalsBar: React.FC<TacticalSignalsBarProps> = ({
  onTriggerSignal,
  lastSentSignal,
}) => {
  const [signals, setSignals] = useState<CustomSignal[]>([]);
  const [customNote, setCustomNote] = useState<string>('');
  const [showAddModal, setShowAddModal] = useState<boolean>(false);

  // New Signal Form State
  const [newType, setNewType] = useState<string>('');
  const [newLabel, setNewLabel] = useState<string>('');
  const [newShortLabel, setNewShortLabel] = useState<string>('');
  const [newHotkey, setNewHotkey] = useState<string>('');
  const [newColor, setNewColor] = useState<string>('red');
  const [newDesc, setNewDesc] = useState<string>('');
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);

  const fetchSignals = async () => {
    try {
      const res = await fetch('/api/signals');
      const data = await res.json();
      if (data.signals && Array.isArray(data.signals)) {
        setSignals(data.signals);
        localStorage.setItem('cracker_custom_signals', JSON.stringify(data.signals));
      }
    } catch (err) {
      console.error('Failed to load signals:', err);
    }
  };

  useEffect(() => {
    const cached = localStorage.getItem('cracker_custom_signals');
    if (cached) {
      try {
        const parsed = JSON.parse(cached);
        if (Array.isArray(parsed) && parsed.length > 0) {
          setSignals(parsed);
        }
      } catch (e) {
        // Ignore cache parse error
      }
    }
    fetchSignals();
  }, []);

  // Keyboard hotkeys [1] to [9]
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (
        document.activeElement?.tagName === 'INPUT' ||
        document.activeElement?.tagName === 'TEXTAREA'
      ) {
        return;
      }

      const match = signals.find((s) => s.hotkey === e.key);
      if (match) {
        e.preventDefault();
        onTriggerSignal(match.type, customNote.trim() || undefined);
        setCustomNote('');
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [signals, onTriggerSignal, customNote]);

  const handleSendCustom = (e: React.FormEvent) => {
    e.preventDefault();
    if (!customNote.trim()) return;
    onTriggerSignal('DONT_ANSWER', customNote.trim());
    setCustomNote('');
  };

  const handleCreateSignal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newLabel.trim()) return;
    setIsSubmitting(true);

    const typeCode = (newType.trim() || newLabel.trim().toUpperCase().replace(/[^A-Z0-9]/g, '_')).toUpperCase();

    try {
      const res = await fetch('/api/signals', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          type: typeCode,
          label: newLabel.trim(),
          short_label: newShortLabel.trim() || newLabel.trim(),
          hotkey: newHotkey.trim() || String(Math.min(9, signals.length + 1)),
          color: newColor,
          description: newDesc.trim(),
        }),
      });
      if (res.ok) {
        await fetchSignals();
        setShowAddModal(false);
        setNewLabel('');
        setNewType('');
        setNewShortLabel('');
        setNewHotkey('');
        setNewDesc('');
      } else {
        const errData = await res.json();
        console.error('Failed to save signal:', errData);
      }
    } catch (err) {
      console.error('Failed to create custom signal:', err);
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleDeleteSignal = async (sigType: string, e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      const res = await fetch(`/api/signals/${encodeURIComponent(sigType)}`, {
        method: 'DELETE',
      });
      if (res.ok) {
        setSignals((prev) => {
          const updated = prev.filter((s) => s.type !== sigType);
          localStorage.setItem('cracker_custom_signals', JSON.stringify(updated));
          return updated;
        });
      }
    } catch (err) {
      console.error('Failed to delete signal:', err);
    }
  };

  const getSignalIcon = (type: string) => {
    if (type.includes('DONT') || type.includes('DANGER')) return <OctagonAlert className="w-3.5 h-3.5" />;
    if (type.includes('CLARIF')) return <HelpCircle className="w-3.5 h-3.5" />;
    if (type.includes('SLOW')) return <Gauge className="w-3.5 h-3.5" />;
    if (type.includes('AGAIN') || type.includes('REPEAT')) return <RotateCcw className="w-3.5 h-3.5" />;
    if (type.includes('GOOD') || type.includes('WRAP')) return <CheckCheck className="w-3.5 h-3.5" />;
    return <Zap className="w-3.5 h-3.5" />;
  };

  return (
    <div className="bg-neutral-50/95 dark:bg-[#16171a] backdrop-blur border-b border-neutral-200 dark:border-neutral-800 px-3 sm:px-4 py-1.5 flex flex-wrap md:flex-nowrap items-center justify-between gap-2 transition-colors">
      {/* Compact Pastel Signal Pills */}
      <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar py-0.5 flex-1 min-w-0">
        <div className="hidden lg:flex items-center gap-1 text-[10px] font-mono font-bold uppercase text-neutral-400 mr-1 flex-shrink-0">
          <Zap className="w-3 h-3 text-amber-500" />
          <span>SIGNALS</span>
        </div>

        {signals.slice(0, 8).map((sig) => {
          const isRecentlySent = lastSentSignal === sig.type;
          const style = getSignalStyling(sig.color);

          return (
            <div
              key={sig.type}
              onClick={() => {
                onTriggerSignal(sig.type, customNote.trim() || undefined);
                setCustomNote('');
              }}
              className={`group relative flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-xs font-semibold font-mono cursor-pointer transition-all duration-150 flex-shrink-0 select-none ${
                style.bg
              } ${style.border} ${style.text} ${
                isRecentlySent
                  ? 'ring-2 ring-neutral-500 scale-95 shadow-xs'
                  : 'hover:shadow-xs'
              }`}
            >
              <span className="flex-shrink-0">{getSignalIcon(sig.type)}</span>
              <span className="tracking-wide uppercase text-[11px] font-bold whitespace-nowrap">{sig.short_label || sig.label}</span>
              {sig.hotkey && (
                <span className="text-[10px] font-bold opacity-60 bg-black/5 dark:bg-white/10 px-1 rounded">
                  {sig.hotkey}
                </span>
              )}

              <button
                type="button"
                onClick={(e) => handleDeleteSignal(sig.type, e)}
                className="opacity-0 group-hover:opacity-100 hover:text-red-600 transition ml-0.5 p-0.5 rounded-full"
                title={`Delete ${sig.label}`}
              >
                <X className="w-3 h-3" />
              </button>
            </div>
          );
        })}

        {signals.length < 8 && (
          <button
            type="button"
            onClick={() => setShowAddModal(true)}
            className="flex items-center gap-1 px-2.5 py-1 rounded-full border border-dashed border-neutral-300 dark:border-neutral-700 text-neutral-500 dark:text-neutral-400 hover:border-neutral-500 hover:text-neutral-800 dark:hover:text-neutral-200 text-xs font-mono font-medium transition flex-shrink-0"
            title="Add a custom tactical signal"
          >
            <Plus className="w-3.5 h-3.5" />
            <span className="text-[11px]">Signal</span>
          </button>
        )}
      </div>

      {/* Emergency custom banner note */}
      <form onSubmit={handleSendCustom} className="flex items-center gap-1.5 flex-shrink-0 w-full md:w-56">
        <input
          type="text"
          placeholder="Quick note to Runner HUD..."
          value={customNote}
          onChange={(e) => setCustomNote(e.target.value)}
          className="w-full bg-white dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-700 rounded-full px-3 py-1 text-xs text-neutral-900 dark:text-neutral-100 placeholder-neutral-400 focus:outline-none focus:ring-1 focus:ring-neutral-400"
        />
        <button
          type="submit"
          disabled={!customNote.trim()}
          className="p-1.5 rounded-full bg-rose-500 hover:bg-rose-600 text-white disabled:opacity-35 transition flex-shrink-0"
          title="Send alert note to Runner overlay"
        >
          <Send className="w-3.5 h-3.5" />
        </button>
      </form>

      {/* Modal: Add Custom Signal via React Portal */}
      {showAddModal && createPortal(
        <div className="fixed inset-0 z-[9999] flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="bg-white dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 rounded-2xl p-5 max-w-md w-full shadow-2xl">
            <div className="flex items-center justify-between border-b border-neutral-200 dark:border-neutral-800 pb-3 mb-4">
              <div className="flex items-center gap-2">
                <Zap className="w-4 h-4 text-amber-500" />
                <h3 className="font-bold text-sm text-neutral-900 dark:text-white">Create Tactical Signal</h3>
              </div>
              <button
                onClick={() => setShowAddModal(false)}
                className="text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 p-1"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleCreateSignal} className="space-y-3 text-xs">
              <div>
                <label className="block font-medium text-slate-700 dark:text-slate-300 mb-1">Signal Label *</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. STALL FOR TIME"
                  value={newLabel}
                  onChange={(e) => setNewLabel(e.target.value)}
                  className="w-full bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg p-2 text-slate-900 dark:text-white focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block font-medium text-slate-700 dark:text-slate-300 mb-1">Short Label</label>
                  <input
                    type="text"
                    placeholder="e.g. STALL"
                    value={newShortLabel}
                    onChange={(e) => setNewShortLabel(e.target.value)}
                    className="w-full bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg p-2 text-slate-900 dark:text-white focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-700 dark:text-slate-300 mb-1">Hotkey [Key]</label>
                  <input
                    type="text"
                    maxLength={1}
                    placeholder="e.g. 7"
                    value={newHotkey}
                    onChange={(e) => setNewHotkey(e.target.value)}
                    className="w-full bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg p-2 text-slate-900 dark:text-white focus:outline-none"
                  />
                </div>
              </div>

              <div>
                <label className="block font-medium text-slate-700 dark:text-slate-300 mb-1">Color Theme</label>
                <select
                  value={newColor}
                  onChange={(e) => setNewColor(e.target.value)}
                  className="w-full bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg p-2 text-slate-900 dark:text-white focus:outline-none"
                >
                  <option value="red">Red (Urgent / Warning)</option>
                  <option value="amber">Amber (Clarify / Caution)</option>
                  <option value="blue">Blue (Guidance / Pace)</option>
                  <option value="emerald">Emerald (Success / Code Ready)</option>
                  <option value="purple">Purple (Deep Dive / Architecture)</option>
                  <option value="cyan">Cyan (Wrap Up / Summarize)</option>
                </select>
              </div>

              <div>
                <label className="block font-medium text-slate-700 dark:text-slate-300 mb-1">Description</label>
                <input
                  type="text"
                  placeholder="e.g. Ask interviewer to specify scale constraints."
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  className="w-full bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg p-2 text-slate-900 dark:text-white focus:outline-none"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowAddModal(false)}
                  className="px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-400 font-medium"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmitting || !newLabel.trim()}
                  className="px-4 py-1.5 rounded-lg bg-neutral-900 hover:bg-neutral-800 dark:bg-neutral-100 dark:hover:bg-white text-white dark:text-neutral-900 font-semibold transition"
                >
                  {isSubmitting ? 'Saving...' : 'Save Signal'}
                </button>
              </div>
            </form>
          </div>
        </div>,
        document.body
      )}
    </div>
  );
};
