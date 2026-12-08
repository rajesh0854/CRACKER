import { SignalType } from '../types';
import { 
  OctagonAlert, 
  AlertTriangle, 
  HelpCircle, 
  RotateCcw, 
  Search, 
  Gauge, 
  PauseCircle, 
  CornerDownRight, 
  CheckCheck, 
  Flag,
  LucideIcon
} from 'lucide-react';

export interface SignalConfig {
  type: SignalType;
  label: string;
  shortLabel: string;
  Icon: LucideIcon;
  hotkey: string;
  color: 'red' | 'rose' | 'amber' | 'blue' | 'purple' | 'orange' | 'emerald' | 'slate';
  bgClass: string;
  borderClass: string;
  textClass: string;
  description: string;
}

export const SIGNALS: Record<SignalType, SignalConfig> = {
  DONT_ANSWER: {
    type: 'DONT_ANSWER',
    label: 'DO NOT ANSWER',
    shortLabel: 'STOP',
    Icon: OctagonAlert,
    hotkey: '1',
    color: 'red',
    bgClass: 'bg-red-500/10 dark:bg-red-950/40 hover:bg-red-500/20',
    borderClass: 'border-red-500/80',
    textClass: 'text-red-600 dark:text-red-400',
    description: 'Do not respond yet. Stay quiet or buy time.',
  },
  DANGER_WRONG_TRACK: {
    type: 'DANGER_WRONG_TRACK',
    label: 'DANGER: WRONG TRACK',
    shortLabel: 'WRONG TRACK',
    Icon: AlertTriangle,
    hotkey: '2',
    color: 'rose',
    bgClass: 'bg-rose-500/10 dark:bg-rose-950/40 hover:bg-rose-500/20',
    borderClass: 'border-rose-500/80',
    textClass: 'text-rose-600 dark:text-rose-400',
    description: 'Pivot immediately. Your explanation is incorrect.',
  },
  ASK_CLARIFICATION: {
    type: 'ASK_CLARIFICATION',
    label: 'ASK CLARIFICATION',
    shortLabel: 'CLARIFY',
    Icon: HelpCircle,
    hotkey: '3',
    color: 'amber',
    bgClass: 'bg-amber-500/10 dark:bg-amber-950/40 hover:bg-amber-500/20',
    borderClass: 'border-amber-500/70',
    textClass: 'text-amber-600 dark:text-amber-400',
    description: 'Ask the interviewer to clarify constraints or requirements.',
  },
  ASK_AGAIN: {
    type: 'ASK_AGAIN',
    label: 'ASK TO REPEAT',
    shortLabel: 'REPEAT',
    Icon: RotateCcw,
    hotkey: '4',
    color: 'blue',
    bgClass: 'bg-blue-500/10 dark:bg-blue-950/40 hover:bg-blue-500/20',
    borderClass: 'border-blue-500/70',
    textClass: 'text-blue-600 dark:text-blue-400',
    description: 'Ask them to rephrase or repeat to buy 20 seconds.',
  },
  LOOKING_UP: {
    type: 'LOOKING_UP',
    label: 'LOOKING UP ANSWER...',
    shortLabel: 'RESEARCHING',
    Icon: Search,
    hotkey: '5',
    color: 'slate',
    bgClass: 'bg-slate-500/10 dark:bg-slate-800/60 hover:bg-slate-500/20',
    borderClass: 'border-slate-500/70',
    textClass: 'text-slate-700 dark:text-slate-300',
    description: 'Wingman is formulating the optimal solution now.',
  },
  SLOW_DOWN: {
    type: 'SLOW_DOWN',
    label: 'SLOW DOWN PACING',
    shortLabel: 'SLOW DOWN',
    Icon: Gauge,
    hotkey: '6',
    color: 'orange',
    bgClass: 'bg-orange-500/10 dark:bg-orange-950/40 hover:bg-orange-500/20',
    borderClass: 'border-orange-500/70',
    textClass: 'text-orange-600 dark:text-orange-400',
    description: 'You are speaking too quickly. Breathe and pace yourself.',
  },
  TAKE_PAUSE: {
    type: 'TAKE_PAUSE',
    label: 'TAKE A PAUSE',
    shortLabel: 'PAUSE',
    Icon: PauseCircle,
    hotkey: '7',
    color: 'slate',
    bgClass: 'bg-zinc-500/10 dark:bg-zinc-800/60 hover:bg-zinc-500/20',
    borderClass: 'border-zinc-500/70',
    textClass: 'text-zinc-700 dark:text-zinc-300',
    description: 'Say: "Let me think about that for a brief moment."',
  },
  CHANGE_TOPIC: {
    type: 'CHANGE_TOPIC',
    label: 'PIVOT TOPIC',
    shortLabel: 'PIVOT',
    Icon: CornerDownRight,
    hotkey: '8',
    color: 'purple',
    bgClass: 'bg-purple-500/10 dark:bg-purple-950/40 hover:bg-purple-500/20',
    borderClass: 'border-purple-500/70',
    textClass: 'text-purple-600 dark:text-purple-400',
    description: 'Steer back to your area of strength.',
  },
  GOOD_JOB: {
    type: 'GOOD_JOB',
    label: 'EXCELLENT! KEEP GOING',
    shortLabel: 'GREAT JOB',
    Icon: CheckCheck,
    hotkey: '9',
    color: 'emerald',
    bgClass: 'bg-emerald-500/10 dark:bg-emerald-950/40 hover:bg-emerald-500/20',
    borderClass: 'border-emerald-500/70',
    textClass: 'text-emerald-600 dark:text-emerald-400',
    description: 'Spot on explanation. Deliver with confidence.',
  },
  WRAP_UP: {
    type: 'WRAP_UP',
    label: 'WRAP UP ANSWER',
    shortLabel: 'WRAP UP',
    Icon: Flag,
    hotkey: '0',
    color: 'blue',
    bgClass: 'bg-teal-500/10 dark:bg-teal-950/40 hover:bg-teal-500/20',
    borderClass: 'border-teal-500/70',
    textClass: 'text-teal-600 dark:text-teal-400',
    description: 'Conclude your answer now and ask for their feedback.',
  },
};

export function getSignalStyling(color: string = 'blue') {
  switch (color.toLowerCase()) {
    case 'red':
    case 'rose':
      return {
        bg: 'bg-red-50 hover:bg-red-100/80 dark:bg-red-950/35 dark:hover:bg-red-950/55',
        border: 'border-red-200 dark:border-red-900/60',
        text: 'text-red-700 dark:text-red-300',
        glow: 'shadow-red-500/10',
      };
    case 'amber':
    case 'yellow':
    case 'orange':
      return {
        bg: 'bg-amber-50 hover:bg-amber-100/80 dark:bg-amber-950/35 dark:hover:bg-amber-950/55',
        border: 'border-amber-200 dark:border-amber-900/60',
        text: 'text-amber-700 dark:text-amber-300',
        glow: 'shadow-amber-500/10',
      };
    case 'emerald':
    case 'green':
      return {
        bg: 'bg-emerald-50 hover:bg-emerald-100/80 dark:bg-emerald-950/35 dark:hover:bg-emerald-950/55',
        border: 'border-emerald-200 dark:border-emerald-900/60',
        text: 'text-emerald-700 dark:text-emerald-300',
        glow: 'shadow-emerald-500/10',
      };
    case 'purple':
      return {
        bg: 'bg-purple-50 hover:bg-purple-100/80 dark:bg-purple-950/35 dark:hover:bg-purple-950/55',
        border: 'border-purple-200 dark:border-purple-900/60',
        text: 'text-purple-700 dark:text-purple-300',
        glow: 'shadow-purple-500/10',
      };
    case 'cyan':
    case 'teal':
      return {
        bg: 'bg-teal-50 hover:bg-teal-100/80 dark:bg-teal-950/35 dark:hover:bg-teal-950/55',
        border: 'border-teal-200 dark:border-teal-900/60',
        text: 'text-teal-700 dark:text-teal-300',
        glow: 'shadow-teal-500/10',
      };
    default:
      return {
        bg: 'bg-sky-50 hover:bg-sky-100/80 dark:bg-sky-950/35 dark:hover:bg-sky-950/55',
        border: 'border-sky-200 dark:border-sky-900/60',
        text: 'text-sky-700 dark:text-sky-300',
        glow: 'shadow-sky-500/10',
      };
  }
}
