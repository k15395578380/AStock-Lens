import React from 'react';
import { A_DOWN_COLOR, A_DOWN_COLOR_DARK, A_UP_COLOR, A_UP_COLOR_DARK } from '../../api';

const TOKEN_RE =
  /(「[^」]+」|【[^】]+】|[+-]\d+(?:\.\d+)?%|\d+(?:\.\d+)?\s*(?:万亿元|万亿|亿元|亿份|亿|板|家|℃|点|倍|%)|利好|放量|偏强|偏暖|走强|领涨|缩量|风险|承压|回撤|偏弱|回调)/g;

const UP_WORDS = new Set(['利好', '放量', '偏强', '偏暖', '走强', '领涨']);
const DOWN_WORDS = new Set(['缩量', '风险', '承压', '回撤', '偏弱', '回调']);

export const HighlightedText: React.FC<{ text: string; dark?: boolean }> = ({ text, dark = false }) => {
  if (!text) return null;
  const parts = String(text).split(TOKEN_RE);
  return (
    <>
      {parts.map((part, idx) => {
        if (!part) return null;
        if ((part.startsWith('「') && part.endsWith('」')) || (part.startsWith('【') && part.endsWith('】'))) {
          return (
            <span
              key={idx}
              style={{
                color: dark ? '#FDE68A' : '#1E3A8A',
                background: dark ? 'rgba(253,230,138,0.14)' : 'rgba(29,78,216,0.08)',
                padding: '0 3px',
                borderRadius: 3,
                fontWeight: 700,
              }}
            >
              {part}
            </span>
          );
        }
        if (/^\+\d/.test(part) || UP_WORDS.has(part)) {
          return (
            <span
              key={idx}
              style={{
                color: dark ? A_UP_COLOR_DARK : A_UP_COLOR,
                background: /^\+\d/.test(part)
                  ? dark
                    ? 'rgba(248,113,113,0.14)'
                    : 'rgba(220,38,38,0.07)'
                  : 'transparent',
                padding: /^\+\d/.test(part) ? '0 3px' : 0,
                borderRadius: 3,
                fontWeight: 700,
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {part}
            </span>
          );
        }
        if (/^-\d/.test(part) || DOWN_WORDS.has(part)) {
          return (
            <span
              key={idx}
              style={{
                color: dark ? A_DOWN_COLOR_DARK : A_DOWN_COLOR,
                background: /^-\d/.test(part)
                  ? dark
                    ? 'rgba(52,211,153,0.14)'
                    : 'rgba(5,150,105,0.07)'
                  : 'transparent',
                padding: /^-\d/.test(part) ? '0 3px' : 0,
                borderRadius: 3,
                fontWeight: 700,
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {part}
            </span>
          );
        }
        if (/\d/.test(part)) {
          return (
            <span
              key={idx}
              style={{
                color: dark ? '#FDE68A' : '#0F1D3A',
                background: dark ? 'rgba(253,230,138,0.1)' : 'rgba(15,23,42,0.05)',
                padding: '0 3px',
                borderRadius: 3,
                fontWeight: 700,
                fontVariantNumeric: 'tabular-nums',
              }}
            >
              {part}
            </span>
          );
        }
        return <span key={idx}>{part}</span>;
      })}
    </>
  );
};
