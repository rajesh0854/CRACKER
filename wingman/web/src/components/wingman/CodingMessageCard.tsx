import React, { useState } from 'react';
import { CodingSolution } from '../../types';
import {
  Terminal,
  Copy,
  Check,
  Send,
  FileText,
  Clock,
  MessageSquare,
  Lightbulb,
  Keyboard,
} from 'lucide-react';

interface CodingMessageCardProps {
  msgId: string;
  solution: CodingSolution;
  language?: string;
  copiedId: string | null;
  isAiLoading: boolean;
  onCopy: (text: string, id: string) => void;
  onPushToRunner: (text: string, type: 'text' | 'approach' | 'code') => void;
  onQuickFollowUp: (prompt: string) => void;
  canGhostType?: boolean;
  onGhostTypeToRunner?: (code: string) => void;
}

type ActivePanel = 'approach' | 'complexity' | 'script' | null;

export const CodingMessageCard: React.FC<CodingMessageCardProps> = React.memo(({
  msgId,
  solution,
  language = 'python',
  copiedId,
  isAiLoading,
  onCopy,
  onPushToRunner,
  onQuickFollowUp,
  canGhostType = false,
  onGhostTypeToRunner,
}) => {
  const [activePanel, setActivePanel] = useState<ActivePanel>(null);

  const togglePanel = (panel: Exclude<ActivePanel, null>) => {
    setActivePanel((prev) => (prev === panel ? null : panel));
  };

  const complexityText =
    solution.complexity_points?.trim() ||
    `1. Time Complexity: ${solution.time_complexity || 'O(n)'}\n2. Space Complexity: ${solution.space_complexity || 'O(1)'}`;

  return (
    <div className="mt-2.5 space-y-2.5">
      {/* Follow-up text answer (when user asked a conceptual/dry-run question on existing code) */}
      {solution.followup_answer && (
        <div className="p-3 rounded-xl bg-white dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 space-y-2">
          <div className="flex items-center justify-between text-[10px] font-mono font-bold uppercase text-neutral-500">
            <span>FOLLOW-UP EXPLANATION</span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => onCopy(solution.followup_answer!, `${msgId}-fup`)}
                className="p-1 rounded hover:bg-neutral-100 dark:hover:bg-neutral-800 text-neutral-500"
                title="Copy explanation"
              >
                {copiedId === `${msgId}-fup` ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3" />}
              </button>
              <button
                type="button"
                onClick={() => onPushToRunner(solution.followup_answer!, 'text')}
                className="px-2 py-0.5 rounded-md bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-[10px] flex items-center gap-1"
              >
                <Send className="w-2.5 h-2.5" />
                <span>Push</span>
              </button>
            </div>
          </div>
          <div className="whitespace-pre-wrap leading-relaxed text-xs text-neutral-800 dark:text-neutral-200">
            {solution.followup_answer}
          </div>
        </div>
      )}

      {/* Clean Code Block + Single-Row Controls */}
      {solution.code && (
        <div className="rounded-xl bg-neutral-900 border border-neutral-800 text-neutral-100 shadow-sm overflow-hidden">
          <div className="px-3 py-2 bg-neutral-950/70 border-b border-neutral-800 flex flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 font-mono text-[10px] font-bold uppercase text-emerald-400">
              <Terminal className="w-3.5 h-3.5" />
              <span>{language.toUpperCase()}</span>
            </span>

            {/* 3 Options in same row directly before Push Code to Candidate */}
            <div className="flex flex-wrap items-center gap-1.5">
              {solution.approach && (
                <button
                  type="button"
                  onClick={() => togglePanel('approach')}
                  className={`px-2 py-1 rounded-md text-[10px] font-semibold transition flex items-center gap-1 border ${
                    activePanel === 'approach'
                      ? 'bg-neutral-100 text-neutral-900 border-neutral-100'
                      : 'bg-neutral-800 text-neutral-200 border-neutral-700 hover:bg-neutral-700'
                  }`}
                >
                  <FileText className="w-3 h-3" />
                  <span>Approach & Intuition</span>
                </button>
              )}

              {(solution.complexity_points || solution.time_complexity) && (
                <button
                  type="button"
                  onClick={() => togglePanel('complexity')}
                  className={`px-2 py-1 rounded-md text-[10px] font-semibold transition flex items-center gap-1 border ${
                    activePanel === 'complexity'
                      ? 'bg-neutral-100 text-neutral-900 border-neutral-100'
                      : 'bg-neutral-800 text-neutral-200 border-neutral-700 hover:bg-neutral-700'
                  }`}
                >
                  <Clock className="w-3 h-3" />
                  <span>Time Complexity</span>
                </button>
              )}

              {solution.explanation && (
                <button
                  type="button"
                  onClick={() => togglePanel('script')}
                  className={`px-2 py-1 rounded-md text-[10px] font-semibold transition flex items-center gap-1 border ${
                    activePanel === 'script'
                      ? 'bg-neutral-100 text-neutral-900 border-neutral-100'
                      : 'bg-neutral-800 text-neutral-200 border-neutral-700 hover:bg-neutral-700'
                  }`}
                >
                  <MessageSquare className="w-3 h-3" />
                  <span>Verbal Talking Script</span>
                </button>
              )}

              <button
                type="button"
                onClick={() => onCopy(solution.code!, msgId)}
                className="p-1.5 rounded-md bg-neutral-800 hover:bg-neutral-700 text-neutral-300 border border-neutral-700 transition"
                title="Copy code"
              >
                {copiedId === msgId ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
              </button>

              {canGhostType && onGhostTypeToRunner && (
                <button
                  type="button"
                  onClick={() => onGhostTypeToRunner(solution.code!)}
                  title="Type this code directly into Runner's focused IDE via remote screen control"
                  className="px-2.5 py-1 rounded-md bg-indigo-600 hover:bg-indigo-500 text-white font-semibold text-[10px] transition flex items-center gap-1 shadow-xs"
                >
                  <Keyboard className="w-2.5 h-2.5" />
                  <span>Ghost-Type IDE</span>
                </button>
              )}

              <button
                type="button"
                onClick={() => onPushToRunner(solution.code!, 'code')}
                className="px-2.5 py-1 rounded-md bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-[10px] transition flex items-center gap-1 shadow-xs"
              >
                <Send className="w-2.5 h-2.5" />
                <span>Push Code to Candidate</span>
              </button>
            </div>
          </div>

          <pre className="p-3 font-mono text-[11.5px] leading-relaxed overflow-x-auto text-emerald-300 bg-neutral-950/40">
            {solution.code}
          </pre>
        </div>
      )}

      {/* Selected Detail Panel (Approach / Time Complexity / Verbal Script) */}
      {activePanel === 'approach' && solution.approach && (
        <div className="p-3 rounded-xl bg-white dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 space-y-1.5">
          <div className="flex items-center justify-between text-[10px] font-mono font-bold uppercase text-neutral-600 dark:text-neutral-300">
            <span className="flex items-center gap-1.5">
              <FileText className="w-3.5 h-3.5" />
              <span>Approach & Intuition</span>
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => onCopy(solution.approach!, `${msgId}-approach`)}
                className="p-1 rounded hover:bg-neutral-100 dark:hover:bg-neutral-800 text-neutral-500"
                title="Copy approach"
              >
                {copiedId === `${msgId}-approach` ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3" />}
              </button>
              <button
                type="button"
                onClick={() => onPushToRunner(solution.approach!, 'approach')}
                className="px-2 py-0.5 rounded-md bg-neutral-900 dark:bg-neutral-100 text-white dark:text-neutral-900 font-semibold text-[10px] flex items-center gap-1"
              >
                <Send className="w-2.5 h-2.5" />
                <span>Push</span>
              </button>
            </div>
          </div>
          <div className="whitespace-pre-wrap leading-relaxed text-xs text-neutral-800 dark:text-neutral-200">
            {solution.approach}
          </div>
        </div>
      )}

      {activePanel === 'complexity' && (
        <div className="p-3 rounded-xl bg-white dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 space-y-1.5">
          <div className="flex items-center justify-between text-[10px] font-mono font-bold uppercase text-neutral-600 dark:text-neutral-300">
            <span className="flex items-center gap-1.5">
              <Clock className="w-3.5 h-3.5" />
              <span>Time & Space Complexity</span>
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => onCopy(complexityText, `${msgId}-comp`)}
                className="p-1 rounded hover:bg-neutral-100 dark:hover:bg-neutral-800 text-neutral-500"
                title="Copy complexity"
              >
                {copiedId === `${msgId}-comp` ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3" />}
              </button>
              <button
                type="button"
                onClick={() => onPushToRunner(complexityText, 'text')}
                className="px-2 py-0.5 rounded-md bg-neutral-900 dark:bg-neutral-100 text-white dark:text-neutral-900 font-semibold text-[10px] flex items-center gap-1"
              >
                <Send className="w-2.5 h-2.5" />
                <span>Push</span>
              </button>
            </div>
          </div>
          <div className="whitespace-pre-wrap leading-relaxed text-xs text-neutral-800 dark:text-neutral-200">
            {complexityText}
          </div>
        </div>
      )}

      {activePanel === 'script' && solution.explanation && (
        <div className="p-3 rounded-xl bg-white dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 space-y-1.5">
          <div className="flex items-center justify-between text-[10px] font-mono font-bold uppercase text-neutral-600 dark:text-neutral-300">
            <span className="flex items-center gap-1.5">
              <MessageSquare className="w-3.5 h-3.5" />
              <span>Verbal Talking Script</span>
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => onCopy(solution.explanation!, `${msgId}-script`)}
                className="p-1 rounded hover:bg-neutral-100 dark:hover:bg-neutral-800 text-neutral-500"
                title="Copy script"
              >
                {copiedId === `${msgId}-script` ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3" />}
              </button>
              <button
                type="button"
                onClick={() => onPushToRunner(solution.explanation!, 'text')}
                className="px-2 py-0.5 rounded-md bg-neutral-900 dark:bg-neutral-100 text-white dark:text-neutral-900 font-semibold text-[10px] flex items-center gap-1"
              >
                <Send className="w-2.5 h-2.5" />
                <span>Push</span>
              </button>
            </div>
          </div>
          <div className="whitespace-pre-wrap leading-relaxed text-xs text-neutral-800 dark:text-neutral-200">
            {solution.explanation}
          </div>
        </div>
      )}

      {/* Code-Specific Quick Follow-up Chips */}
      {solution.follow_ups && solution.follow_ups.length > 0 && (
        <div className="pt-2 border-t border-neutral-200 dark:border-neutral-800 flex items-center gap-1.5 flex-wrap">
          <span className="text-[10px] font-mono text-neutral-400 font-semibold uppercase flex items-center gap-1 mr-0.5">
            <Lightbulb className="w-3 h-3 text-amber-500" />
            <span>Follow-ups:</span>
          </span>
          {solution.follow_ups.map((chip, idx) => (
            <button
              key={`${msgId}-chip-${idx}`}
              type="button"
              onClick={() => onQuickFollowUp(chip.prompt)}
              disabled={isAiLoading}
              title={chip.prompt}
              className="px-2.5 py-1 rounded-full bg-neutral-100 hover:bg-neutral-200 dark:bg-neutral-800 dark:hover:bg-neutral-700 text-neutral-700 dark:text-neutral-200 border border-neutral-200 dark:border-neutral-700 text-[10.5px] font-medium transition disabled:opacity-40"
            >
              {chip.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
});
