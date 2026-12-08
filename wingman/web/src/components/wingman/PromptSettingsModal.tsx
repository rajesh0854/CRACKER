import React from 'react';
import { createPortal } from 'react-dom';
import { Settings, X, RotateCcw } from 'lucide-react';

export interface CodingSectionsConfig {
  approach: boolean;
  code: boolean;
  complexity: boolean;
  script: boolean;
}

interface PromptSettingsModalProps {
  isOpen: boolean;
  theoryPrompt: string;
  codingPrompt: string;
  codingSections: CodingSectionsConfig;
  isSaving: boolean;
  onChangeTheoryPrompt: (val: string) => void;
  onChangeCodingPrompt: (val: string) => void;
  onChangeCodingSections: React.Dispatch<React.SetStateAction<CodingSectionsConfig>>;
  onResetDefaults: () => void;
  onSave: () => void;
  onClose: () => void;
}

export const PromptSettingsModal: React.FC<PromptSettingsModalProps> = ({
  isOpen,
  theoryPrompt,
  codingPrompt,
  codingSections,
  isSaving,
  onChangeTheoryPrompt,
  onChangeCodingPrompt,
  onChangeCodingSections,
  onResetDefaults,
  onSave,
  onClose,
}) => {
  if (!isOpen) return null;

  return createPortal(
    <div className="fixed inset-0 z-[9999] flex items-center justify-center bg-black/50 backdrop-blur-sm p-4" onClick={onClose}>
      <div
        className="bg-white dark:bg-[#18191c] border border-neutral-200 dark:border-neutral-800 rounded-2xl p-6 max-w-xl w-full shadow-2xl max-h-[90vh] overflow-y-auto"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-neutral-200 dark:border-neutral-800 pb-3 mb-4">
          <div className="flex items-center gap-2">
            <Settings className="w-4 h-4 text-neutral-600 dark:text-neutral-300" />
            <h3 className="font-bold text-sm text-neutral-900 dark:text-white">AI Prompt & Output Settings</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 p-1"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="space-y-4 text-xs">
          <div>
            <label className="block font-bold text-neutral-700 dark:text-neutral-300 mb-1.5 uppercase font-mono text-[11px]">
              1. Theory Questions Prompt
            </label>
            <textarea
              rows={4}
              value={theoryPrompt}
              onChange={(e) => onChangeTheoryPrompt(e.target.value)}
              placeholder="System prompt for theory, behavioral, and architecture questions..."
              className="w-full bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-700 rounded-xl p-3 text-neutral-900 dark:text-neutral-100 font-sans leading-relaxed focus:outline-none focus:ring-2 focus:ring-neutral-400"
            />
          </div>

          <div>
            <label className="block font-bold text-neutral-700 dark:text-neutral-300 mb-1.5 uppercase font-mono text-[11px]">
              2. Coding Assistant Prompt
            </label>
            <textarea
              rows={4}
              value={codingPrompt}
              onChange={(e) => onChangeCodingPrompt(e.target.value)}
              placeholder="System prompt for coding problems, clean variable names, and complexity..."
              className="w-full bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-700 rounded-xl p-3 text-neutral-900 dark:text-neutral-100 font-sans leading-relaxed focus:outline-none focus:ring-2 focus:ring-neutral-400"
            />
          </div>

          <div>
            <label className="block font-bold text-neutral-700 dark:text-neutral-300 mb-1.5 uppercase font-mono text-[11px]">
              3. Coding Output Sections
            </label>
            <div className="grid grid-cols-2 gap-2.5 p-3 rounded-xl bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-700">
              <label className="flex items-center gap-2 cursor-pointer text-xs font-medium text-neutral-800 dark:text-neutral-200 select-none">
                <input
                  type="checkbox"
                  checked={codingSections.approach}
                  onChange={(e) => onChangeCodingSections((prev) => ({ ...prev, approach: e.target.checked }))}
                  className="accent-neutral-900 dark:accent-neutral-100 rounded"
                />
                <span>Approach & Intuition</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer text-xs font-medium text-neutral-800 dark:text-neutral-200 select-none">
                <input
                  type="checkbox"
                  checked={codingSections.code}
                  onChange={(e) => onChangeCodingSections((prev) => ({ ...prev, code: e.target.checked }))}
                  className="accent-neutral-900 dark:accent-neutral-100 rounded"
                />
                <span>Clean Code</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer text-xs font-medium text-neutral-800 dark:text-neutral-200 select-none">
                <input
                  type="checkbox"
                  checked={codingSections.complexity}
                  onChange={(e) => onChangeCodingSections((prev) => ({ ...prev, complexity: e.target.checked }))}
                  className="accent-neutral-900 dark:accent-neutral-100 rounded"
                />
                <span>Time Complexity</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer text-xs font-medium text-neutral-800 dark:text-neutral-200 select-none">
                <input
                  type="checkbox"
                  checked={codingSections.script}
                  onChange={(e) => onChangeCodingSections((prev) => ({ ...prev, script: e.target.checked }))}
                  className="accent-neutral-900 dark:accent-neutral-100 rounded"
                />
                <span>Verbal Talking Script</span>
              </label>
            </div>
          </div>

          <div className="flex items-center justify-between pt-2 border-t border-neutral-200 dark:border-neutral-800">
            <button
              type="button"
              onClick={onResetDefaults}
              className="flex items-center gap-1.5 text-neutral-500 hover:text-neutral-800 dark:hover:text-neutral-200 text-[11px] font-mono transition"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Reset Defaults</span>
            </button>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                className="px-3 py-1.5 rounded-lg border border-neutral-200 dark:border-neutral-700 text-neutral-600 dark:text-neutral-300 font-medium"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={onSave}
                disabled={isSaving}
                className="px-4 py-1.5 rounded-lg bg-neutral-900 hover:bg-neutral-800 dark:bg-neutral-100 dark:text-neutral-900 text-white font-semibold transition"
              >
                {isSaving ? 'Saving...' : 'Save'}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>,
    document.body
  );
};
