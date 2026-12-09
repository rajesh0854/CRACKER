import React, { useState, useEffect } from 'react';
import { ActiveRunnerSession, NetworkInfo } from '../types';
import { ThemeToggle } from './ThemeToggle';
import { LanSecureModal } from './wingman/LanSecureModal';
import {
  Bot,
  Wifi,
  ArrowRight,
  Copy,
  Check,
  Radio,
  Laptop,
  Terminal,
  ShieldCheck,
  RefreshCw,
  Monitor,
  Loader2,
} from 'lucide-react';

interface WingmanConnectViewProps {
  initialCode?: string;
  initialName?: string;
  onConnect: (runnerId: string, name: string) => void;
}

const formatOsLabel = (os?: string) => {
  const lower = (os || '').toLowerCase();
  if (lower === 'macos' || lower === 'darwin') return 'macOS';
  if (lower === 'ubuntu' || lower === 'linux') return 'Ubuntu';
  return os ? os : 'Desktop';
};

export const WingmanConnectView: React.FC<WingmanConnectViewProps> = ({
  initialName = 'Wingman 1',
  onConnect,
}) => {
  const [displayName, setDisplayName] = useState<string>(initialName || 'Wingman 1');
  const [networkInfo, setNetworkInfo] = useState<NetworkInfo | null>(null);
  const [activeSessions, setActiveSessions] = useState<ActiveRunnerSession[]>([]);
  const [isRefreshing, setIsRefreshing] = useState<boolean>(false);
  const [copiedHost, setCopiedHost] = useState<boolean>(false);
  const [showLanModal, setShowLanModal] = useState<boolean>(false);

  const fetchActiveSessions = async (showSpinner = false) => {
    if (showSpinner) setIsRefreshing(true);
    try {
      const res = await fetch('/api/sessions/active');
      if (res.ok) {
        const data = await res.json();
        if (Array.isArray(data.sessions)) {
          setActiveSessions(data.sessions);
        }
      }
    } catch {
      // Ignore transient polling errors
    } finally {
      if (showSpinner) setIsRefreshing(false);
    }
  };

  useEffect(() => {
    fetch('/api/network-info')
      .then((res) => res.json())
      .then((data: NetworkInfo) => setNetworkInfo(data))
      .catch((err) => console.error('Network info unavailable:', err));

    fetchActiveSessions();
    const timer = setInterval(() => fetchActiveSessions(false), 1500);
    return () => clearInterval(timer);
  }, []);

  const handleCopyHost = () => {
    if (!networkInfo) return;
    navigator.clipboard.writeText(`${networkInfo.primary_ip}:${networkInfo.port}`);
    setCopiedHost(true);
    setTimeout(() => setCopiedHost(false), 2000);
  };

  const handleDirectConnect = (sess: ActiveRunnerSession) => {
    const targetId = (sess.runner_id || sess.session_code).trim().toUpperCase();
    onConnect(targetId, displayName.trim() || 'Wingman 1');
  };

  return (
    <div className="min-h-screen flex flex-col justify-between transition-colors duration-200 bg-neutral-100 dark:bg-[#111214] text-neutral-900 dark:text-neutral-100 font-sans">
      {/* Top Header */}
      <header className="border-b border-neutral-200 dark:border-neutral-800 bg-white/90 dark:bg-[#18191c]/90 backdrop-blur px-6 py-3.5 flex items-center justify-between transition-colors">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-xl bg-neutral-900 dark:bg-neutral-100 text-white dark:text-neutral-900 flex items-center justify-center shadow-sm">
            <Bot className="w-4 h-4" />
          </div>
          <div className="flex items-center gap-2">
            <span className="font-mono font-black tracking-wider text-base text-neutral-900 dark:text-white">
              CRACKER
            </span>
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-mono font-bold bg-neutral-100 text-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 border border-neutral-200 dark:border-neutral-700">
              WINGMAN HUB
            </span>
          </div>
        </div>

        <div className="flex items-center gap-2.5">
          {networkInfo && (
            <button
              type="button"
              onClick={handleCopyHost}
              title="Copy Wingman Hub host:port for Runner --host flag"
              className="hidden sm:flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-mono bg-neutral-100 dark:bg-neutral-800 hover:bg-neutral-200 dark:hover:bg-neutral-700 border border-neutral-200 dark:border-neutral-700 text-neutral-700 dark:text-neutral-300 transition"
            >
              <Wifi className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
              <span>{networkInfo.primary_ip}:{networkInfo.port}</span>
              {copiedHost ? (
                <Check className="w-3.5 h-3.5 text-emerald-500" />
              ) : (
                <Copy className="w-3.5 h-3.5 text-neutral-400" />
              )}
            </button>
          )}

          <button
            type="button"
            onClick={() => setShowLanModal(true)}
            className="text-xs font-mono px-2.5 py-1.5 rounded-lg bg-neutral-100 dark:bg-neutral-800 hover:bg-neutral-200 dark:hover:bg-neutral-700 border border-neutral-200 dark:border-neutral-700 text-neutral-700 dark:text-neutral-300 transition"
          >
            WiFi / Tunnel
          </button>

          <ThemeToggle showLabel={false} />
        </div>
      </header>

      {/* Main Content */}
      <main className="max-w-lg w-full mx-auto p-4 md:p-8 flex-1 flex flex-col justify-center space-y-5">
        <div className="bg-white dark:bg-[#18191c] rounded-2xl border border-neutral-200 dark:border-neutral-800 shadow-lg p-6 md:p-8 transition-all">
          <div className="flex items-center justify-between pb-4 mb-5 border-b border-neutral-100 dark:border-neutral-800">
            <div className="flex items-center gap-3">
              <div className="p-2.5 rounded-xl bg-neutral-100 dark:bg-neutral-800 border border-neutral-200 dark:border-neutral-700 text-neutral-700 dark:text-neutral-200">
                <Radio className="w-5 h-5" />
              </div>
              <div>
                <h1 className="text-base font-bold font-mono text-neutral-900 dark:text-white">
                  ACTIVE RUNNER SESSIONS
                </h1>
                <p className="text-[11px] font-mono text-neutral-500 dark:text-neutral-400">
                  Click any live Runner below to connect directly
                </p>
              </div>
            </div>
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-pulse" />
          </div>

          <div className="mb-5">
            <label className="block text-xs font-mono font-bold uppercase text-neutral-600 dark:text-neutral-300 mb-1.5">
              Wingman Display Name
            </label>
            <input
              type="text"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder="Wingman 1"
              className="w-full bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-700 rounded-xl px-3.5 py-2.5 text-sm text-neutral-900 dark:text-neutral-100 focus:outline-none focus:ring-2 focus:ring-neutral-400"
            />
          </div>

          {/* Live Active Runners */}
          <div>
            <div className="flex items-center justify-between mb-2.5">
              <span className="text-[11px] font-mono font-bold uppercase tracking-wider text-neutral-500 dark:text-neutral-400 flex items-center gap-1.5">
                <ShieldCheck className="w-3.5 h-3.5 text-emerald-500" />
                <span>Live Runners ({activeSessions.length})</span>
              </span>
              <button
                type="button"
                onClick={() => fetchActiveSessions(true)}
                className="text-[10px] font-mono text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 flex items-center gap-1"
              >
                <RefreshCw className={`w-3 h-3 ${isRefreshing ? 'animate-spin' : ''}`} />
                <span>Refresh</span>
              </button>
            </div>

            {activeSessions.length === 0 ? (
              <div className="p-6 rounded-xl bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 text-center space-y-2">
                <div className="flex items-center justify-center gap-2 text-xs font-mono text-neutral-500 dark:text-neutral-400">
                  <Loader2 className="w-4 h-4 animate-spin text-emerald-500" />
                  <span>Waiting for a Runner to come online...</span>
                </div>
                <p className="text-[11px] font-mono text-neutral-500 dark:text-neutral-400">
                  Start Runner on Ubuntu or macOS with{' '}
                  <code className="text-neutral-800 dark:text-neutral-200 font-bold">./runner.sh</code>
                </p>
              </div>
            ) : (
              <div className="space-y-2.5">
                {activeSessions.map((sess) => {
                  const key = sess.runner_id || sess.session_code;
                  const osLabel = formatOsLabel(sess.runner_os);
                  const displayTitle = sess.runner_name || `Runner (${osLabel})`;
                  return (
                    <button
                      key={key}
                      type="button"
                      onClick={() => handleDirectConnect(sess)}
                      className="w-full p-3.5 rounded-xl bg-neutral-50 dark:bg-neutral-900 hover:bg-emerald-50/60 dark:hover:bg-emerald-950/30 border border-neutral-200 dark:border-neutral-800 hover:border-emerald-400 dark:hover:border-emerald-700 transition flex items-center justify-between text-left group"
                    >
                      <div className="flex items-center gap-3">
                        <div className="w-10 h-10 rounded-xl bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-900 flex items-center justify-center flex-shrink-0">
                          <Laptop className="w-5 h-5" />
                        </div>
                        <div>
                          <div className="text-sm font-mono font-bold text-neutral-900 dark:text-neutral-100 flex items-center gap-1.5 flex-wrap">
                            <span>{displayTitle}</span>
                            <span className="px-1.5 py-0.5 rounded bg-neutral-200 dark:bg-neutral-800 text-[10px] font-bold text-neutral-700 dark:text-neutral-300">
                              {osLabel}
                            </span>
                            {sess.screen_available && (
                              <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-indigo-50 dark:bg-indigo-950/50 text-indigo-700 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800 text-[9px] font-bold uppercase">
                                <Monitor className="w-2.5 h-2.5" />
                                <span>{sess.screen_controlling ? 'Control' : sess.screen_streaming ? 'Screen Live' : 'Screen Ready'}</span>
                              </span>
                            )}
                          </div>
                          <div className="text-[11px] font-mono text-neutral-500 dark:text-neutral-400 mt-0.5">
                            {sess.overlay_connected ? 'Overlay Online' : 'Screen Agent Online'} • {sess.wingmen_count} Wingman
                          </div>
                        </div>
                      </div>
                      <span className="px-3 py-1.5 rounded-lg bg-neutral-900 dark:bg-neutral-100 text-white dark:text-neutral-900 text-xs font-mono font-bold group-hover:translate-x-0.5 transition flex items-center gap-1">
                        <span>Connect</span>
                        <ArrowRight className="w-3.5 h-3.5" />
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* Runner Launch Quick Reference */}
        <div className="p-4 rounded-2xl bg-white/80 dark:bg-[#18191c]/80 border border-neutral-200 dark:border-neutral-800 text-[11px] font-mono text-neutral-600 dark:text-neutral-400 space-y-1.5">
          <div className="font-bold text-neutral-800 dark:text-neutral-200 flex items-center gap-1.5">
            <Terminal className="w-3.5 h-3.5 text-emerald-600" />
            <span>Runner Launch Command (Ubuntu &amp; macOS)</span>
          </div>
          <div>
            <code className="text-neutral-800 dark:text-neutral-200 font-semibold">./runner.sh</code>
            {networkInfo && (
              <span className="text-neutral-400"> (or <code>./runner.sh start --host {networkInfo.primary_ip}:{networkInfo.port}</code>)</span>
            )}
          </div>
          <div className="text-[10px] text-neutral-400">
            HTTPS / WSS SSL is enabled by default for both Wingman and Runner.
          </div>
        </div>
      </main>

      {/* Footer */}
      <footer className="border-t border-neutral-200 dark:border-neutral-800 px-6 py-3 text-center text-[11px] font-mono text-neutral-400 dark:text-neutral-500">
        CRACKER v4.0 • WINGMAN MISSION CONTROL
      </footer>

      <LanSecureModal isOpen={showLanModal} onClose={() => setShowLanModal(false)} />
    </div>
  );
};
