import React, { useRef, useEffect } from 'react';
import { ChatMessage } from '../../types';
import { CodingMessageCard } from './CodingMessageCard';
import { TheoryMessageCard } from './TheoryMessageCard';
import {
  HelpCircle,
  Code2,
  Brain,
  Plus,
  Settings,
  Sparkles,
  Loader2,
  Send,
  Zap,
} from 'lucide-react';

export type AiMode = 'qa' | 'coding';

interface AIChatPaneProps {
  aiMode: AiMode;
  onChangeMode: (mode: AiMode) => void;
  programmingLanguage: string;
  onChangeLanguage: (lang: string) => void;
  messages: ChatMessage[];
  validTurnCount: number;
  aiQuery: string;
  onChangeQuery: (q: string) => void;
  isAiLoading: boolean;
  rawTranscriptText?: string | null;
  copiedId: string | null;
  onCopy: (text: string, id: string) => void;
  onClearMemory: () => void;
  onOpenSettings: () => void;
  onAskAi: (queryOverride?: string) => void;
  onPushToRunner: (text: string, type: 'text' | 'approach' | 'code') => void;
  canGhostType?: boolean;
  onGhostTypeToRunner?: (code: string) => void;
}

export const AIChatPane: React.FC<AIChatPaneProps> = React.memo(({
  aiMode,
  onChangeMode,
  programmingLanguage,
  onChangeLanguage,
  messages,
  validTurnCount,
  aiQuery,
  onChangeQuery,
  isAiLoading,
  rawTranscriptText,
  copiedId,
  onCopy,
  onClearMemory,
  onOpenSettings,
  onAskAi,
  onPushToRunner,
  canGhostType = false,
  onGhostTypeToRunner,
}) => {
  const scrollRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, isAiLoading, aiMode]);

  return (
    <section className="flex flex-col bg-white dark:bg-[#18191c] border border-neutral-200 dark:border-neutral-800 rounded-2xl shadow-sm overflow-hidden h-full min-h-0">
      {/* Header: Tabs on LEFT | New, Memory, Settings on RIGHT */}
      <div className="px-3 py-2 border-b border-neutral-200 dark:border-neutral-800 bg-neutral-50 dark:bg-[#1d1e22] flex flex-wrap items-center justify-between gap-2 flex-shrink-0">
        {/* Left side: Theory Questions | Coding Assistant + Language */}
        <div className="flex items-center gap-2 flex-wrap">
          <div className="flex items-center bg-neutral-200/80 dark:bg-neutral-800 p-0.5 rounded-lg border border-neutral-300/80 dark:border-neutral-700 text-xs font-semibold">
            <button
              type="button"
              onClick={() => onChangeMode('qa')}
              className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md transition ${
                aiMode === 'qa'
                  ? 'bg-white dark:bg-neutral-900 text-neutral-900 dark:text-white shadow-xs'
                  : 'text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white'
              }`}
            >
              <HelpCircle className="w-3.5 h-3.5" />
              <span>Theory Questions</span>
            </button>
            <button
              type="button"
              onClick={() => onChangeMode('coding')}
              className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md transition ${
                aiMode === 'coding'
                  ? 'bg-white dark:bg-neutral-900 text-neutral-900 dark:text-white shadow-xs'
                  : 'text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white'
              }`}
            >
              <Code2 className="w-3.5 h-3.5" />
              <span>Coding Assistant</span>
            </button>
          </div>

          {aiMode === 'coding' && (
            <select
              value={programmingLanguage}
              onChange={(e) => onChangeLanguage(e.target.value)}
              aria-label="Programming Language"
              className="bg-white dark:bg-neutral-800 border border-neutral-200 dark:border-neutral-700 rounded-lg px-2 py-1 text-xs font-mono text-neutral-700 dark:text-neutral-200 focus:outline-none"
            >
              <option value="python">Python</option>
              <option value="javascript">JavaScript</option>
              <option value="typescript">TypeScript</option>
              <option value="java">Java</option>
              <option value="cpp">C++</option>
              <option value="go">Go</option>
            </select>
          )}
        </div>

        {/* Right side: New | Memory | Settings */}
        <div className="flex items-center gap-1.5 flex-shrink-0">
          <button
            type="button"
            onClick={onClearMemory}
            disabled={validTurnCount === 0}
            className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white dark:bg-neutral-800 hover:bg-neutral-100 dark:hover:bg-neutral-700 text-neutral-700 dark:text-neutral-200 border border-neutral-200 dark:border-neutral-700 text-xs font-mono font-medium transition disabled:opacity-40"
            title={`Start a new ${aiMode === 'coding' ? 'Coding' : 'Theory'} topic`}
          >
            <Plus className="w-3.5 h-3.5" />
            <span>New</span>
          </button>

          <div
            className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-neutral-100 dark:bg-neutral-800 border border-neutral-200 dark:border-neutral-700 text-xs font-mono font-medium text-neutral-700 dark:text-neutral-300"
            title={`${validTurnCount} ${aiMode === 'coding' ? 'Coding' : 'Theory'} turns in separate memory`}
          >
            <Brain className="w-3.5 h-3.5 text-neutral-500" />
            <span>Memory: {validTurnCount}</span>
          </div>

          <button
            type="button"
            onClick={onOpenSettings}
            className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-white dark:bg-neutral-800 hover:bg-neutral-100 dark:hover:bg-neutral-700 text-neutral-700 dark:text-neutral-200 border border-neutral-200 dark:border-neutral-700 text-xs font-mono font-medium transition"
            title="Prompt & output settings"
          >
            <Settings className="w-3.5 h-3.5" />
            <span>Settings</span>
          </button>
        </div>
      </div>

      {/* Scrollable Chat History */}
      <div ref={scrollRef} className="flex-1 min-h-0 p-3 sm:p-4 overflow-y-auto space-y-3.5">
        {messages.map((msg) => {
          const isAi = msg.sender === 'ai';
          return (
            <div
              key={msg.id}
              className={`flex flex-col ${isAi ? 'items-start' : 'items-end'}`}
            >
              <div className="flex items-center gap-1.5 mb-1 text-[10px] font-mono text-neutral-400">
                <span className="flex items-center gap-1 font-semibold">
                  {isAi ? (
                    <>
                      <Sparkles className="w-3 h-3 text-neutral-500" />
                      <span>CO-PILOT</span>
                    </>
                  ) : (
                    <span>YOU</span>
                  )}
                </span>
                <span>•</span>
                <span>{new Date(msg.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
              </div>

              <div
                className={`max-w-[96%] sm:max-w-[92%] rounded-2xl p-3.5 text-xs leading-relaxed ${
                  isAi
                    ? 'bg-neutral-50 dark:bg-neutral-900/80 border border-neutral-200 dark:border-neutral-800 text-neutral-900 dark:text-neutral-100 w-full'
                    : 'bg-neutral-800 dark:bg-neutral-200 text-white dark:text-neutral-900'
                }`}
              >
                {msg.theory ? (
                  <TheoryMessageCard
                    msgId={msg.id}
                    theory={msg.theory}
                    copiedId={copiedId}
                    isAiLoading={isAiLoading}
                    onCopy={onCopy}
                    onPushToRunner={onPushToRunner}
                    onQuickFollowUp={(prompt) => onAskAi(prompt)}
                  />
                ) : msg.solution ? (
                  <>
                    <div className="whitespace-pre-wrap font-sans font-medium text-neutral-700 dark:text-neutral-300">
                      {msg.text}
                    </div>
                    <CodingMessageCard
                      msgId={msg.id}
                      solution={msg.solution}
                      language={msg.language || programmingLanguage}
                      copiedId={copiedId}
                      isAiLoading={isAiLoading}
                      onCopy={onCopy}
                      onPushToRunner={onPushToRunner}
                      onQuickFollowUp={(prompt) => onAskAi(prompt)}
                      canGhostType={canGhostType}
                      onGhostTypeToRunner={onGhostTypeToRunner}
                    />
                  </>
                ) : (
                  <div className="whitespace-pre-wrap font-sans">{msg.text}</div>
                )}

                {/* Fallback Push button for plain AI text messages (not welcome/error) */}
                {isAi && !msg.solution && !msg.theory && !msg.id.startsWith('welcome-') && !msg.id.startsWith('err-') && (
                  <div className="mt-2.5 pt-2 border-t border-neutral-200 dark:border-neutral-800 flex justify-end">
                    <button
                      type="button"
                      onClick={() => onPushToRunner(msg.text, 'text')}
                      className="px-2.5 py-1 rounded-md bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-[10px] transition flex items-center gap-1"
                    >
                      <Send className="w-3 h-3" />
                      <span>Push to Candidate</span>
                    </button>
                  </div>
                )}
              </div>
            </div>
          );
        })}

        {isAiLoading && (
          <div className="flex items-center gap-2 p-3 rounded-xl bg-neutral-100 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 text-neutral-700 dark:text-neutral-300 text-xs font-mono">
            <Loader2 className="w-4 h-4 animate-spin" />
            <span>Generating {aiMode === 'coding' ? 'human-style code & follow-ups' : 'spoken response & example'}...</span>
          </div>
        )}
      </div>

      {/* Always-Visible Pinned Chat Input Bar */}
      <div className="p-2.5 sm:p-3 border-t border-neutral-200 dark:border-neutral-800 bg-neutral-50 dark:bg-[#1d1e22] flex flex-col gap-2 flex-shrink-0">
        {rawTranscriptText && (
          <div className="flex items-center justify-between gap-2 px-2.5 py-1 rounded-lg bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-900/60 text-[11px]">
            <div className="flex items-center gap-1.5 truncate text-amber-800 dark:text-amber-300 min-w-0">
              <Zap className="w-3 h-3 flex-shrink-0" />
              <span className="font-semibold flex-shrink-0">Live:</span>
              <span className="truncate italic">"{rawTranscriptText}"</span>
            </div>
            <button
              type="button"
              onClick={() => onAskAi(rawTranscriptText)}
              className="px-2 py-0.5 rounded bg-neutral-900 hover:bg-neutral-800 dark:bg-neutral-100 dark:text-neutral-900 text-white font-bold text-[10px] flex-shrink-0 transition flex items-center gap-1"
            >
              <Sparkles className="w-2.5 h-2.5" />
              <span>Solve This</span>
            </button>
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            onAskAi();
          }}
          className="flex items-center gap-2"
        >
          <input
            type="text"
            value={aiQuery}
            onChange={(e) => onChangeQuery(e.target.value)}
            placeholder={
              aiMode === 'coding'
                ? `Ask coding problem in ${programmingLanguage} (e.g. "LRU Cache" or "Two Sum")...`
                : 'Ask theory or system design question (e.g. "How does Redis persistence work?")...'
            }
            className="flex-1 min-w-0 bg-white dark:bg-neutral-900 border border-neutral-300 dark:border-neutral-700 rounded-xl px-3.5 py-2 text-xs text-neutral-900 dark:text-neutral-100 placeholder-neutral-400 focus:outline-none focus:ring-2 focus:ring-neutral-400"
          />
          <button
            type="submit"
            disabled={isAiLoading || !aiQuery.trim()}
            className="px-4 py-2 rounded-xl bg-neutral-900 hover:bg-neutral-800 dark:bg-neutral-100 dark:hover:bg-white text-white dark:text-neutral-900 font-semibold text-xs transition flex items-center gap-1.5 disabled:opacity-40 flex-shrink-0"
          >
            <span>Ask</span>
            <Sparkles className="w-3.5 h-3.5" />
          </button>
        </form>
      </div>
    </section>
  );
});
