import React, { useRef } from 'react';
import { useScreenShare } from '../hooks/useScreenShare';
import { RemoteScreenPane } from './wingman/RemoteScreenPane';

interface ScreenPopoutViewProps {
  sessionCode: string;
  wingmanName: string;
}

export const ScreenPopoutView: React.FC<ScreenPopoutViewProps> = ({ sessionCode, wingmanName }) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const screen = useScreenShare({
    sessionCode,
    wingmanName,
    enabled: Boolean(sessionCode),
    autoAccept: true,
    autoControl: true,
    canvasRef,
  });

  return (
    <div className="h-dvh w-screen bg-black p-1.5 flex flex-col">
      <RemoteScreenPane
        sessionCode={sessionCode}
        wingmanName={wingmanName}
        canvasRef={canvasRef}
        screen={screen}
        isPopout={true}
      />
    </div>
  );
};
