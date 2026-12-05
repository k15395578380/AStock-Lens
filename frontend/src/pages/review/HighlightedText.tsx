import React from 'react';

export const HighlightedText: React.FC<{ text: string }> = ({ text }) => {
  if (!text) return null;
  const parts = text.split(
    /([+-]?\d+(?:\.\d+)?%|(?:\d+(?:\.\d+)?)\s*(?:亿元|亿份|亿|万亿|板|家|℃)|利好|放量|缩量|偏强|偏暖|风险)/g
  );
  return (
    <>
      {parts.map((part, idx) => {
        if (!part) return null;
        if (/^\+\d/.test(part) || ['利好', '放量', '偏强', '偏暖'].includes(part)) {
          return (
            <span
              key={idx}
              style={{ color: '#cf1322', fontWeight: 700, background: '#fff1f0', padding: '0 3px', borderRadius: 3 }}
            >
              {part}
            </span>
          );
        }
        if (/^-\d/.test(part) || ['缩量', '风险'].includes(part)) {
          return (
            <span
              key={idx}
              style={{ color: '#15803d', fontWeight: 700, background: '#f0fdf4', padding: '0 3px', borderRadius: 3 }}
            >
              {part}
            </span>
          );
        }
        if (/\d/.test(part)) {
          return (
            <span key={idx} style={{ color: '#1d4ed8', fontWeight: 700 }}>
              {part}
            </span>
          );
        }
        return <span key={idx}>{part}</span>;
      })}
    </>
  );
};
