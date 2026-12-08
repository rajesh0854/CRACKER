import { useState, useEffect } from 'react';
import { ThemeProvider } from './context/ThemeContext';
import { WingmanConnectView } from './components/WingmanConnectView';
import { WingmanView } from './components/WingmanView';
import { ScreenPopoutView } from './components/ScreenPopoutView';

function AppContent() {
  const [connectedCode, setConnectedCode] = useState<string>('');
  const [initialCode, setInitialCode] = useState<string>('');
  const [displayName, setDisplayName] = useState<string>('Wingman 1');
  const [isScreenPopout, setIsScreenPopout] = useState<boolean>(false);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const sessionParam = params.get('session');
    const nameParam = params.get('name');

    if (sessionParam) {
      setInitialCode(sessionParam.toUpperCase());
    }
    if (nameParam) {
      setDisplayName(nameParam);
    }
    if (window.location.pathname === '/screen' && sessionParam) {
      setIsScreenPopout(true);
      setConnectedCode(sessionParam.toUpperCase());
    }
  }, []);

  const handleConnect = (code: string, name: string) => {
    const cleanCode = code.toUpperCase();
    setConnectedCode(cleanCode);
    setDisplayName(name || 'Wingman 1');
    window.history.pushState({}, '', `/wingman?session=${cleanCode}`);
  };

  const handleExit = () => {
    setConnectedCode('');
    window.history.pushState({}, '', '/');
  };

  if (isScreenPopout && connectedCode) {
    return (
      <ScreenPopoutView
        sessionCode={connectedCode}
        wingmanName={displayName || 'Wingman Screen'}
      />
    );
  }

  if (connectedCode) {
    return (
      <WingmanView
        sessionCode={connectedCode}
        wingmanName={displayName || 'Wingman 1'}
        onExit={handleExit}
      />
    );
  }

  return (
    <WingmanConnectView
      initialCode={initialCode}
      initialName={displayName}
      onConnect={handleConnect}
    />
  );
}

export function App() {
  return (
    <ThemeProvider>
      <AppContent />
    </ThemeProvider>
  );
}

export default App;
