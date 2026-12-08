import React from 'react';
import { TheoryResponse } from '../../types';
import { Copy, Check, Send, Lightbulb, BookOpen, MessageCircle } from 'lucide-react';

interface TheoryMessageCardProps {
  msgId: string;
  theory: TheoryResponse;
  copiedId: string | null;
  isAiLoading: boolean;
  onCopy: (text: string, id: string) => void;
  onPushToRunner: (text: string, type: 'text' | 'approach' | 'code') => void;
  onQuickFollowUp: (prompt: string) => void;
}

export const TheoryMessageCard: React.FC<TheoryMessageCardProps> = React.memo(({
  msgId,
  theory,
  copiedId,
  isAiLoading,
  onCopy,
  onPushToRunner,
  onQuickFollowUp,
}) => {
  return (
    <div className="space-y-2.5">
      {/* 1. Short Spoken Response */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between gap-2">
          <span className="inline-flex items-center gap-1 text-[10px] font-mono font-bold uppercase text-neutral-500 dark:text-neutral-400">
            <MessageCircle className="w-3 h-3 text-emerald-600" />
            <span>Short Spoken Response</span>
          </span>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => onCopy(theory.short_answer, `${msgId}-short`)}
              className="p-1 rounded hover:bg-neutral-200/70 dark:hover:bg-neutral-800 text-neutral-500"
              title="Copy short response"
            >
              {copiedId === `${msgId}-short` ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3" />}
            </button>
            <button
              type="button"
              onClick={() => onPushToRunner(theory.short_answer, 'text')}
              className="px-2 py-0.5 rounded-md bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-[10px] flex items-center gap-1 transition"
            >
              <Send className="w-2.5 h-2.5" />
              <span>Push Short</span>
            </button>
          </div>
        </div>
        <div className="whitespace-pre-wrap leading-relaxed text-xs text-neutral-900 dark:text-neutral-100">
          {theory.short_answer}
        </div>
      </div>

      {/* 2. Detailed Explanation & Simple Example */}
      {theory.detailed_explanation && (
        <div className="p-3 rounded-xl bg-white dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <span className="inline-flex items-center gap-1 text-[10px] font-mono font-bold uppercase text-neutral-500 dark:text-neutral-400">
              <BookOpen className="w-3 h-3 text-neutral-500" />
              <span>Explanation & Simple Example</span>
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => onCopy(theory.detailed_explanation!, `${msgId}-detail`)}
                className="p-1 rounded hover:bg-neutral-100 dark:hover:bg-neutral-800 text-neutral-500"
                title="Copy detailed explanation"
              >
                {copiedId === `${msgId}-detail` ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3" />}
              </button>
              <button
                type="button"
                onClick={() => onPushToRunner(theory.detailed_explanation!, 'approach')}
                className="px-2 py-0.5 rounded-md bg-neutral-900 dark:bg-neutral-100 text-white dark:text-neutral-900 font-semibold text-[10px] flex items-center gap-1 transition"
              >
                <Send className="w-2.5 h-2.5" />
                <span>Push Example</span>
              </button>
            </div>
          </div>
          <div className="whitespace-pre-wrap leading-relaxed text-xs text-neutral-700 dark:text-neutral-300">
            {theory.detailed_explanation}
          </div>
        </div>
      )}

      {/* Quick Follow-ups */}
      {theory.follow_ups && theory.follow_ups.length > 0 && (
        <div className="pt-2 border-t border-neutral-200 dark:border-neutral-800 flex items-center gap-1.5 flex-wrap">
          <span className="text-[10px] font-mono text-neutral-400 font-semibold uppercase flex items-center gap-1 mr-0.5">
            <Lightbulb className="w-3 h-3 text-amber-500" />
            <span>Follow-ups:</span>
          </span>
          {theory.follow_ups.map((chip, idx) => (
            <button
              key={`${msgId}-tchip-${idx}`}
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
