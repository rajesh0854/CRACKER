import React, { useState, useEffect } from 'react';
import { X, BarChart3, Sparkles, Loader2, CheckCircle2, XCircle } from 'lucide-react';

interface AnalyticsModalProps {
  sessionCode: string;
  onClose: () => void;
}

export const AnalyticsModal: React.FC<AnalyticsModalProps> = ({ sessionCode, onClose }) => {
  const [report, setReport] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch(`/api/sessions/${sessionCode}/analytics`)
      .then((res) => res.json())
      .then((data) => setReport(data))
      .catch((err) => console.error(err))
      .finally(() => setLoading(false));
  }, [sessionCode]);

  const rightCount = report?.right_answers_count ?? 0;
  const wrongCount = report?.wrong_answers_count ?? 0;
  const totalRated = rightCount + wrongCount;
  const accuracy = report?.accuracy_percentage;

  return (
    <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm flex items-center justify-center p-4" onClick={onClose}>
      <div
        className="bg-white dark:bg-[#18191c] border border-neutral-200 dark:border-neutral-800 rounded-2xl max-w-2xl w-full p-5 sm:p-6 shadow-2xl max-h-[90vh] overflow-y-auto text-neutral-800 dark:text-neutral-100 transition-colors"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between pb-4 border-b border-neutral-200 dark:border-neutral-800">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-xl bg-neutral-100 dark:bg-neutral-800 border border-neutral-200 dark:border-neutral-700 flex items-center justify-center text-neutral-700 dark:text-neutral-200">
              <BarChart3 className="w-4 h-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-neutral-900 dark:text-white">Interview Session Analytics</h2>
              <p className="text-xs text-neutral-500 dark:text-neutral-400 font-mono">SESSION: {sessionCode}</p>
            </div>
          </div>

          <button
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-800 text-neutral-400 hover:text-neutral-700 dark:hover:text-white transition"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {loading ? (
          <div className="py-16 flex flex-col items-center justify-center text-neutral-400 text-sm">
            <Loader2 className="w-6 h-6 animate-spin text-neutral-600 mb-2" />
            <span>Compiling interview analytics...</span>
          </div>
        ) : !report ? (
          <div className="py-16 text-center text-neutral-400 text-sm">
            No analytics available for this session.
          </div>
        ) : (
          <div className="space-y-4 mt-5 text-xs">
            {/* Top Stat Badges */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-center">
              <div className="bg-emerald-50 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-900/60 p-3 rounded-xl">
                <div className="text-2xl font-black text-emerald-700 dark:text-emerald-400 font-mono flex items-center justify-center gap-1">
                  <CheckCircle2 className="w-5 h-5" />
                  <span>{rightCount}</span>
                </div>
                <div className="text-[11px] text-emerald-700 dark:text-emerald-300 uppercase tracking-wider mt-1 font-semibold">
                  Right Answers
                </div>
              </div>

              <div className="bg-rose-50 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-900/60 p-3 rounded-xl">
                <div className="text-2xl font-black text-rose-700 dark:text-rose-400 font-mono flex items-center justify-center gap-1">
                  <XCircle className="w-5 h-5" />
                  <span>{wrongCount}</span>
                </div>
                <div className="text-[11px] text-rose-700 dark:text-rose-300 uppercase tracking-wider mt-1 font-semibold">
                  Wrong Answers
                </div>
              </div>

              <div className="bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 p-3 rounded-xl">
                <div className="text-2xl font-black text-neutral-800 dark:text-neutral-100 font-mono">
                  {report.total_answers_transmitted ?? 0}
                </div>
                <div className="text-[11px] text-neutral-500 dark:text-neutral-400 uppercase tracking-wider mt-1 font-semibold">
                  Answers Sent
                </div>
              </div>

              <div className="bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 p-3 rounded-xl">
                <div className="text-2xl font-black text-neutral-800 dark:text-neutral-100 font-mono">
                  {report.total_signals_fired ?? 0}
                </div>
                <div className="text-[11px] text-neutral-500 dark:text-neutral-400 uppercase tracking-wider mt-1 font-semibold">
                  Signals Fired
                </div>
              </div>
            </div>

            {/* Accuracy Progress Bar */}
            <div className="p-3.5 rounded-xl bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800">
              <div className="flex items-center justify-between mb-1.5 font-mono">
                <span className="font-bold text-neutral-700 dark:text-neutral-300 uppercase text-[11px]">
                  Answer Accuracy ({totalRated} rated)
                </span>
                <span className="font-bold text-neutral-900 dark:text-white">
                  {accuracy !== null && accuracy !== undefined ? `${accuracy}%` : 'Not rated yet'}
                </span>
              </div>
              <div className="h-2.5 w-full rounded-full bg-neutral-200 dark:bg-neutral-800 overflow-hidden flex">
                {totalRated > 0 && (
                  <>
                    <div
                      className="bg-emerald-500 h-full transition-all"
                      style={{ width: `${(rightCount / totalRated) * 100}%` }}
                    />
                    <div
                      className="bg-rose-500 h-full transition-all"
                      style={{ width: `${(wrongCount / totalRated) * 100}%` }}
                    />
                  </>
                )}
              </div>
            </div>

            {/* Rated Answers Log */}
            {Array.isArray(report.answers_log) && report.answers_log.length > 0 && (
              <div className="p-3.5 rounded-xl bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 space-y-2 max-h-52 overflow-y-auto">
                <div className="font-mono font-bold text-neutral-600 dark:text-neutral-400 uppercase text-[11px]">
                  Answer & Verdict Breakdown ({report.answers_log.length})
                </div>
                {report.answers_log.map((ans: any, idx: number) => (
                  <div
                    key={ans.id || idx}
                    className="p-2.5 rounded-lg bg-white dark:bg-[#18191c] border border-neutral-200 dark:border-neutral-800 flex items-start justify-between gap-2"
                  >
                    <div className="min-w-0 flex-1">
                      <span className="text-[10px] font-mono uppercase text-neutral-400 block">
                        {ans.type} • {ans.sender}
                      </span>
                      <p className="text-neutral-800 dark:text-neutral-200 line-clamp-2 whitespace-pre-wrap">
                        {ans.text}
                      </p>
                    </div>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] font-mono font-bold flex-shrink-0 border ${
                        ans.verdict === 'correct'
                          ? 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-900'
                          : ans.verdict === 'wrong'
                          ? 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/40 dark:text-rose-300 dark:border-rose-900'
                          : 'bg-neutral-100 text-neutral-500 border-neutral-200 dark:bg-neutral-800 dark:text-neutral-400 dark:border-neutral-700'
                      }`}
                    >
                      {ans.verdict === 'correct' ? '✓ Right' : ans.verdict === 'wrong' ? '✗ Wrong' : 'Unrated'}
                    </span>
                  </div>
                ))}
              </div>
            )}

            {/* AI Summary */}
            {report.ai_executive_summary && (
              <div className="p-4 rounded-xl bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800">
                <div className="flex items-center gap-1.5 font-mono font-bold text-neutral-700 dark:text-neutral-300 mb-2">
                  <Sparkles className="w-3.5 h-3.5 text-neutral-600 dark:text-neutral-400" />
                  <span className="uppercase text-[11px]">AI Debrief & Performance Summary</span>
                </div>
                <div className="text-neutral-700 dark:text-neutral-300 leading-relaxed font-sans text-xs whitespace-pre-wrap">
                  {report.ai_executive_summary}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
