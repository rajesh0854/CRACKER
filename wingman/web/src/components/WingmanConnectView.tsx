import React, { useState, useEffect, useRef } from 'react';
import { ActiveRunnerSession, NetworkInfo } from '../types';
import { ThemeToggle } from './ThemeToggle';
import { LanSecureModal } from './wingman/LanSecureModal';
import {
  Bot,
  Wifi,
  ArrowRight,
  Copy,
  Check,
  AlertCircle,
  Loader2,
  Radio,
  Laptop,
  Terminal,
  ShieldCheck,
  RefreshCw,
  Monitor,
} from 'lucide-react';

interface WingmanConnectViewProps {
  initialCode?: string;
  initialName?: string;
  onConnect: (code: string, name: string) => void;
}

const formatOsLabel = (os?: string) => {
  const lower = (os || '').toLowerCase();
  if (lower === 'macos' || lower === 'darwin') return 'macOS';
  if (lower === 'ubuntu' || lower === 'linux') return 'Ubuntu';
  return os ? os : 'Desktop';
};

export const WingmanConnectView: React.FC<WingmanConnectViewProps> = ({
  initialCode = '',
  initialName = 'Wingman 1',
  onConnect,
}) => {
  const [pinCode, setPinCode] = useState<string>(initialCode.slice(0, 4).toUpperCase());
  const [displayName, setDisplayName] = useState<string>(initialName || 'Wingman 1');
  const [isValidating, setIsValidating] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [networkInfo, setNetworkInfo] = useState<NetworkInfo | null>(null);
  const [activeSessions, setActiveSessions] = useState<ActiveRunnerSession[]>([]);
  const [copiedHost, setCopiedHost] = useState<boolean>(false);
  const [showLanModal, setShowLanModal] = useState<boolean>(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const fetchActiveSessions = async () => {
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
    }
  };

  useEffect(() => {
    fetch('/api/network-info')
      .then((res) => res.json())
      .then((data: NetworkInfo) => setNetworkInfo(data))
      .catch((err) => console.error('Network info unavailable:', err));

    fetchActiveSessions();
    const timer = setInterval(fetchActiveSessions, 3000);

    if (inputRef.current) {
      inputRef.current.focus();
    }

    return () => clearInterval(timer);
  }, []);

  const handlePinChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const raw = e.target.value.replace(/[^0-9A-Za-z]/g, '').toUpperCase();
    if (raw.length <= 4) {
      setPinCode(raw);
      if (errorMessage) setErrorMessage(null);
    }
  };

  const handleCopyHost = () => {
    if (!networkInfo) return;
    navigator.clipboard.writeText(`${networkInfo.primary_ip}:${networkInfo.port}`);
    setCopiedHost(true);
    setTimeout(() => setCopiedHost(false), 2000);
  };

  const connectWithCode = async (codeToJoin: string) => {
    const cleanCode = codeToJoin.trim().toUpperCase();
    if (cleanCode.length !== 4) {
      setErrorMessage('Please enter the 4-digit code shown on the Runner Stealth Overlay');
      return;
    }

    setIsValidating(true);
    setErrorMessage(null);

    try {
      const res = await fetch(`/api/sessions/${cleanCode}`);
      if (!res.ok) {
        setErrorMessage('Session code not found. Start the Runner overlay first and verify the 4-digit code.');
        setIsValidating(false);
        return;
      }

      const data = await res.json();
      if (!data.active && data.exists === false) {
        setErrorMessage('This session has already ended or is inactive.');
        setIsValidating(false);
        return;
      }

      onConnect(cleanCode, displayName.trim() || 'Wingman 1');
    } catch (err) {
      console.error('Failed to validate session:', err);
      setErrorMessage('Could not reach Wingman Hub server. Verify the server is running.');
    } finally {
      setIsValidating(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    connectWithCode(pinCode);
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
                  CONNECT TO RUNNER
                </h1>
                <p className="text-[11px] font-mono text-neutral-500 dark:text-neutral-400">
                  Enter the 4-digit code shown on the Runner Stealth Overlay
                </p>
              </div>
            </div>
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-pulse" />
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label className="text-xs font-mono font-bold uppercase text-neutral-600 dark:text-neutral-300">
                  Runner Session Code *
                </label>
                <span className="text-[10px] font-mono text-neutral-400">
                  Auto-generated by Runner
                </span>
              </div>
              <input
                ref={inputRef}
                type="text"
                maxLength={4}
                value={pinCode}
                onChange={handlePinChange}
                placeholder="• • • •"
                autoComplete="off"
                autoFocus
                className="w-full font-mono text-center text-3xl font-black tracking-[0.5em] py-3.5 px-4 rounded-xl border border-neutral-300 dark:border-neutral-700 bg-neutral-50 dark:bg-neutral-900 text-neutral-900 dark:text-neutral-100 placeholder-neutral-400 focus:outline-none focus:ring-2 focus:ring-neutral-400 focus:border-neutral-500 transition"
              />
            </div>

            <div>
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

            {errorMessage && (
              <div className="flex items-center gap-2 p-3 rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900 text-rose-700 dark:text-rose-300 text-xs font-mono">
                <AlertCircle className="w-4 h-4 flex-shrink-0" />
                <span>{errorMessage}</span>
              </div>
            )}

            <button
              type="submit"
              disabled={isValidating || pinCode.trim().length !== 4}
              className="w-full py-3.5 px-4 rounded-xl bg-neutral-900 hover:bg-neutral-800 dark:bg-neutral-100 dark:hover:bg-white text-white dark:text-neutral-900 font-bold text-sm shadow-sm transition flex items-center justify-center gap-2 disabled:opacity-40 disabled:cursor-not-allowed"
            >
              {isValidating ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span className="font-mono text-xs">Connecting to Runner...</span>
                </>
              ) : (
                <>
                  <span>Enter Wingman Mission Control</span>
                  <ArrowRight className="w-4 h-4" />
                </>
              )}
            </button>
          </form>

          {/* Active / Waiting Runners on LAN */}
          <div className="mt-6 pt-5 border-t border-neutral-100 dark:border-neutral-800">
            <div className="flex items-center justify-between mb-2.5">
              <span className="text-[11px] font-mono font-bold uppercase tracking-wider text-neutral-500 dark:text-neutral-400 flex items-center gap-1.5">
                <ShieldCheck className="w-3.5 h-3.5 text-emerald-500" />
                <span>Active / Waiting Runners (LAN)</span>
              </span>
              <button
                type="button"
                onClick={fetchActiveSessions}
                className="text-[10px] font-mono text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 flex items-center gap-1"
              >
                <RefreshCw className="w-3 h-3" />
                <span>Refresh</span>
              </button>
            </div>

            {activeSessions.length === 0 ? (
              <div className="p-3 rounded-xl bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-800 text-[11px] font-mono text-neutral-500 dark:text-neutral-400 text-center">
                No Runner overlays detected yet. Launch <code className="text-neutral-800 dark:text-neutral-200 font-bold">runner/macos/start.sh</code> or{' '}
                <code className="text-neutral-800 dark:text-neutral-200 font-bold">runner/ubuntu/start.sh</code> on the interview machine.
              </div>
            ) : (
              <div className="space-y-2">
                {activeSessions.map((sess) => (
                  <button
                    key={sess.session_code}
                    type="button"
                    onClick={() => {
                      setPinCode(sess.session_code);
                      connectWithCode(sess.session_code);
                    }}
                    className="w-full p-3 rounded-xl bg-neutral-50 dark:bg-neutral-900 hover:bg-neutral-100 dark:hover:bg-neutral-800 border border-neutral-200 dark:border-neutral-800 hover:border-neutral-400 transition flex items-center justify-between text-left group"
                  >
                    <div className="flex items-center gap-2.5">
                      <span className="px-2 py-1 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-400 font-mono font-black text-sm tracking-widest border border-emerald-200 dark:border-emerald-900">
                        {sess.session_code}
                      </span>
                      <div>
                        <div className="text-xs font-mono font-bold text-neutral-800 dark:text-neutral-200 flex items-center gap-1.5 flex-wrap">
                          <Laptop className="w-3.5 h-3.5 text-neutral-400" />
                          <span>Runner ({formatOsLabel(sess.runner_os)})</span>
                          {sess.screen_available && (
                            <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-indigo-50 dark:bg-indigo-950/50 text-indigo-700 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800 text-[9px] font-bold uppercase">
                              <Monitor className="w-2.5 h-2.5" />
                              <span>{sess.screen_controlling ? 'Control' : sess.screen_streaming ? 'Screen Live' : 'Screen Ready'}</span>
                            </span>
                          )}
                        </div>
                        <div className="text-[10px] font-mono text-neutral-500 dark:text-neutral-400">
                          {sess.runner_connected ? 'Overlay Online' : 'Registered • Connecting...'} • {sess.wingmen_count} Wingman
                        </div>
                      </div>
                    </div>
                    <span className="text-xs font-mono font-bold text-neutral-700 dark:text-neutral-300 group-hover:translate-x-0.5 transition flex items-center gap-1">
                      <span>Join</span>
                      <ArrowRight className="w-3.5 h-3.5" />
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Runner Launch Quick Reference */}
        <div className="p-4 rounded-2xl bg-white/80 dark:bg-[#18191c]/80 border border-neutral-200 dark:border-neutral-800 text-[11px] font-mono text-neutral-600 dark:text-neutral-400 space-y-1.5">
          <div className="font-bold text-neutral-800 dark:text-neutral-200 flex items-center gap-1.5">
            <Terminal className="w-3.5 h-3.5 text-emerald-600" />
            <span>Runner Stealth Overlay Launch Commands</span>
          </div>
          <div>
            <span className="text-neutral-400">macOS: </span>
            <code className="text-neutral-800 dark:text-neutral-200 font-semibold">./runner/macos/start.sh</code>
            {networkInfo && (
              <span className="text-neutral-400"> (or <code>--host {networkInfo.primary_ip}:{networkInfo.port}</code>)</span>
            )}
          </div>
          <div>
            <span className="text-neutral-400">Ubuntu: </span>
            <code className="text-neutral-800 dark:text-neutral-200 font-semibold">./runner/ubuntu/start.sh</code>
            <span className="text-neutral-400"> (Overlay + Screen Share)</span>
          </div>
          <div className="text-[10px] text-neutral-400">
            Optional flags: <code>--overlay-only</code> • <code>--screen-only</code> • <code>--view-only</code>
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
