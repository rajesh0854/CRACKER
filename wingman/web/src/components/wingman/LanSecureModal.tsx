import React, { useState } from 'react';
import { createPortal } from 'react-dom';
import { 
  X, 
  Copy, 
  Check, 
  ShieldCheck, 
  Wifi, 
  ExternalLink, 
  Lock, 
  Sparkles, 
  Smartphone
} from 'lucide-react';

interface LanSecureModalProps {
  isOpen: boolean;
  onClose: () => void;
}

export const LanSecureModal: React.FC<LanSecureModalProps> = ({ isOpen, onClose }) => {
  const [activeTab, setActiveTab] = useState<'flags' | 'https' | 'tunnel'>('flags');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  if (!isOpen) return null;

  const currentHost = typeof window !== 'undefined' ? window.location.host : '192.168.x.x:8420';
  const currentHostname = typeof window !== 'undefined' ? window.location.hostname : '192.168.x.x';
  const lanHttpUrl = `http://${currentHost}`;
  const lanHttpsUrl = `https://${currentHostname}:8420`;
  const flagUrl = 'chrome://flags/#unsafely-treat-insecure-origin-as-secure';
  const edgeFlagUrl = 'edge://flags/#unsafely-treat-insecure-origin-as-secure';

  const copyToClipboard = (text: string, key: string) => {
    navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 2500);
  };

  const modalContent = (
    <div className="fixed inset-0 z-[99999] flex items-center justify-center p-4 bg-black/75 backdrop-blur-md animate-in fade-in duration-200">
      <div 
        className="relative w-full max-w-xl bg-white dark:bg-[#0f172a] rounded-2xl shadow-2xl border border-slate-200 dark:border-slate-800 flex flex-col max-h-[92vh] overflow-hidden text-slate-800 dark:text-slate-100 font-sans"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-6 py-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between bg-slate-50 dark:bg-slate-900/60">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20">
              <Wifi className="w-5 h-5" />
            </div>
            <div>
              <h3 className="font-bold text-base text-slate-900 dark:text-white flex items-center gap-1.5 font-mono">
                Multi-Device WiFi Dictation Setup
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Enable voice dictation across separate systems on the same WiFi
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Tab Switcher */}
        <div className="flex border-b border-slate-200 dark:border-slate-800 px-6 pt-3 bg-slate-100/50 dark:bg-slate-900/30 gap-2">
          <button
            onClick={() => setActiveTab('flags')}
            className={`pb-2.5 px-3 text-xs font-bold font-mono transition border-b-2 flex items-center gap-1.5 ${
              activeTab === 'flags'
                ? 'border-emerald-500 text-emerald-600 dark:text-emerald-400'
                : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
            }`}
          >
            <Sparkles className="w-3.5 h-3.5" />
            <span>Chrome/Edge (30s Fix)</span>
          </button>
          <button
            onClick={() => setActiveTab('https')}
            className={`pb-2.5 px-3 text-xs font-bold font-mono transition border-b-2 flex items-center gap-1.5 ${
              activeTab === 'https'
                ? 'border-emerald-500 text-emerald-600 dark:text-emerald-400'
                : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
            }`}
          >
            <Lock className="w-3.5 h-3.5" />
            <span>Local HTTPS</span>
          </button>
          <button
            onClick={() => setActiveTab('tunnel')}
            className={`pb-2.5 px-3 text-xs font-bold font-mono transition border-b-2 flex items-center gap-1.5 ${
              activeTab === 'tunnel'
                ? 'border-emerald-500 text-emerald-600 dark:text-emerald-400'
                : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
            }`}
          >
            <Smartphone className="w-3.5 h-3.5" />
            <span>Mobile / Safari Tunnel</span>
          </button>
        </div>

        {/* Tab Contents */}
        <div className="p-6 overflow-y-auto space-y-4 text-xs">
          {activeTab === 'flags' && (
            <div className="space-y-4 animate-in fade-in duration-150">
              <div className="p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-800 dark:text-emerald-300">
                <span className="font-bold flex items-center gap-1.5 mb-1">
                  <Sparkles className="w-3.5 h-3.5 text-emerald-500 inline-block flex-shrink-0" />
                  <span>Recommended: Takes 30 seconds, 0 warnings</span>
                </span>
                Chromium browsers (Chrome, Edge, Brave) provide a native flag to treat local network IPs as secure contexts, giving 100% microphone and Web Speech API access over WiFi.
              </div>

              {/* Step 1 */}
              <div className="flex gap-3 items-start">
                <span className="w-5 h-5 rounded-full bg-emerald-500 text-white font-bold flex items-center justify-center flex-shrink-0 text-[11px] mt-0.5">
                  1
                </span>
                <div className="flex-1 space-y-1.5">
                  <span className="font-bold text-slate-900 dark:text-white">
                    Open the Secure Origin flag in your browser:
                  </span>
                  <div className="flex items-center gap-2 bg-slate-100 dark:bg-slate-800 p-2 rounded-xl font-mono text-[11px] border border-slate-200 dark:border-slate-700">
                    <span className="text-slate-600 dark:text-slate-300 flex-1 truncate select-all">
                      {flagUrl}
                    </span>
                    <button
                      onClick={() => copyToClipboard(flagUrl, 'flag')}
                      className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[10px] font-bold transition flex items-center gap-1"
                    >
                      {copiedKey === 'flag' ? (
                        <>
                          <Check className="w-3 h-3" />
                          <span>Copied</span>
                        </>
                      ) : (
                        <>
                          <Copy className="w-3 h-3" />
                          <span>Copy URL</span>
                        </>
                      )}
                    </button>
                  </div>
                  <p className="text-[11px] text-slate-400">
                    Paste this into a new tab in Chrome (or <code className="text-slate-300">{edgeFlagUrl}</code> in Edge) and press Enter.
                  </p>
                </div>
              </div>

              {/* Step 2 */}
              <div className="flex gap-3 items-start">
                <span className="w-5 h-5 rounded-full bg-emerald-500 text-white font-bold flex items-center justify-center flex-shrink-0 text-[11px] mt-0.5">
                  2
                </span>
                <div className="flex-1 space-y-1.5">
                  <span className="font-bold text-slate-900 dark:text-white">
                    Paste your Runner's LAN URL into the text box:
                  </span>
                  <div className="flex items-center gap-2 bg-slate-100 dark:bg-slate-800 p-2 rounded-xl font-mono text-[11px] border border-slate-200 dark:border-slate-700">
                    <span className="text-emerald-600 dark:text-emerald-400 font-bold flex-1 truncate select-all">
                      {lanHttpUrl}
                    </span>
                    <button
                      onClick={() => copyToClipboard(lanHttpUrl, 'lan')}
                      className="px-2.5 py-1 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-[10px] font-bold transition flex items-center gap-1"
                    >
                      {copiedKey === 'lan' ? (
                        <>
                          <Check className="w-3 h-3" />
                          <span>Copied</span>
                        </>
                      ) : (
                        <>
                          <Copy className="w-3 h-3" />
                          <span>Copy LAN URL</span>
                        </>
                      )}
                    </button>
                  </div>
                </div>
              </div>

              {/* Step 3 */}
              <div className="flex gap-3 items-start">
                <span className="w-5 h-5 rounded-full bg-emerald-500 text-white font-bold flex items-center justify-center flex-shrink-0 text-[11px] mt-0.5">
                  3
                </span>
                <div className="flex-1">
                  <span className="font-bold text-slate-900 dark:text-white">
                    Set dropdown to <span className="text-emerald-600 dark:text-emerald-400 font-mono">"Enabled"</span> and click <span className="text-blue-600 dark:text-blue-400 font-mono">"Relaunch"</span>.
                  </span>
                  <p className="text-[11px] text-slate-400 mt-1">
                    Once Chrome relaunches, return here. Voice dictation will work immediately with 0 errors!
                  </p>
                </div>
              </div>
            </div>
          )}

          {activeTab === 'https' && (
            <div className="space-y-4 animate-in fade-in duration-150">
              <div className="p-3.5 rounded-xl bg-blue-500/10 border border-blue-500/30 text-blue-800 dark:text-blue-300">
                <span className="font-bold block mb-1">Native Local HTTPS</span>
                CRACKER includes a built-in auto-SSL engine that generates a local certificate for your WiFi IP address.
              </div>

              <div className="space-y-2">
                <span className="font-bold text-slate-900 dark:text-white block">
                  1. Launch Wingman Hub with SSL (inside wingman/):
                </span>
                <div className="p-2.5 bg-slate-900 text-emerald-400 font-mono text-[11px] rounded-xl flex items-center justify-between border border-slate-700">
                  <code>./start.sh --ssl</code>
                  <button
                    onClick={() => copyToClipboard('./start.sh --ssl', 'cmd-ssl')}
                    className="text-xs text-slate-400 hover:text-white"
                  >
                    {copiedKey === 'cmd-ssl' ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                  </button>
                </div>
              </div>

              <div className="space-y-2">
                <span className="font-bold text-slate-900 dark:text-white block">
                  2. Open the HTTPS link:
                </span>
                <a
                  href={lanHttpsUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="p-3 rounded-xl bg-slate-100 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 flex items-center justify-between hover:border-emerald-500 transition group"
                >
                  <span className="font-mono text-emerald-600 dark:text-emerald-400 font-bold">
                    {lanHttpsUrl}
                  </span>
                  <ExternalLink className="w-4 h-4 text-slate-400 group-hover:text-emerald-500" />
                </a>
                <p className="text-[11px] text-slate-400">
                  Note: On first load, your browser will ask to trust the self-signed certificate. Click <strong>"Advanced"</strong> then <strong>"Proceed to {currentHostname} (unsafe)"</strong>.
                </p>
              </div>
            </div>
          )}

          {activeTab === 'tunnel' && (
            <div className="space-y-4 animate-in fade-in duration-150">
              <div className="p-3.5 rounded-xl bg-purple-500/10 border border-purple-500/30 text-purple-800 dark:text-purple-300">
                <span className="font-bold block mb-1">Authentic Public HTTPS (Zero Browser Warnings)</span>
                Ideal for iPhones, iPads, Safari, and remote Wingmen outside your WiFi network.
              </div>

              <div className="space-y-2">
                <span className="font-bold text-slate-900 dark:text-white block">
                  Run Wingman with tunnel mode enabled (inside wingman/):
                </span>
                <div className="p-2.5 bg-slate-900 text-purple-300 font-mono text-[11px] rounded-xl flex items-center justify-between border border-slate-700">
                  <code>./start.sh --tunnel</code>
                  <button
                    onClick={() => copyToClipboard('./start.sh --tunnel', 'tunnel-cmd')}
                    className="text-xs text-slate-400 hover:text-white"
                  >
                    {copiedKey === 'tunnel-cmd' ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                  </button>
                </div>
                <p className="text-[11px] text-slate-400">
                  This generates a free, trusted public URL (e.g. <code className="text-slate-300">https://xyz.trycloudflare.com</code>) with a real DigiCert SSL certificate recognized natively by every device.
                </p>
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-3.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/60 flex items-center justify-between">
          <div className="flex items-center gap-1.5 text-[11px] text-slate-400">
            <ShieldCheck className="w-3.5 h-3.5 text-emerald-500" />
            <span>Encrypted zero-latency relay</span>
          </div>
          <button
            onClick={onClose}
            className="px-4 py-1.5 rounded-xl bg-slate-200 dark:bg-slate-800 hover:bg-slate-300 dark:hover:bg-slate-700 text-slate-800 dark:text-slate-200 text-xs font-semibold transition"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );

  return typeof document !== 'undefined' ? createPortal(modalContent, document.body) : null;
};
