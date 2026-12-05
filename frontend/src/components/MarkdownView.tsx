import React from 'react';
import ReactMarkdown from 'react-markdown';

function renderCellInline(text: string): React.ReactNode {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return <strong key={idx}>{part.slice(2, -2)}</strong>;
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

function parseTableBlock(block: string, key: number): React.ReactNode {
  const lines = block
    .trim()
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean);
  if (lines.length < 2) {
    return <ReactMarkdown key={key}>{block}</ReactMarkdown>;
  }
  const splitRow = (row: string) =>
    row
      .replace(/^\|/, '')
      .replace(/\|$/, '')
      .split('|')
      .map((c) => c.trim());

  const headers = splitRow(lines[0]);
  const bodyRows = lines.slice(2).map(splitRow);

  return (
    <div key={key} style={{ overflowX: 'auto', margin: '12px 0' }}>
      <table className="md-report-table">
        <thead>
          <tr>
            {headers.map((h, i) => (
              <th key={i}>{renderCellInline(h)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {bodyRows.map((r, rIdx) => (
            <tr key={rIdx}>
              {headers.map((_, cIdx) => (
                <td key={cIdx}>{renderCellInline(r[cIdx] ?? '')}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export const MarkdownView: React.FC<{ content: string }> = ({ content }) => {
  if (!content) return null;
  const normalized = content.replace(/\r\n/g, '\n');
  const tableRegex = /(?:^|\n)(\|.+\|[ \t]*\n\|[-:\s|]+\|[ \t]*\n(?:\|.*\|[ \t]*(?:\n|$))+)/g;

  const elements: React.ReactNode[] = [];
  let lastIdx = 0;
  let match: RegExpExecArray | null;
  let k = 0;

  while ((match = tableRegex.exec(normalized)) !== null) {
    const matchStart = match.index + (match[0].startsWith('\n') ? 1 : 0);
    if (matchStart > lastIdx) {
      const mdChunk = normalized.slice(lastIdx, matchStart);
      if (mdChunk.trim()) {
        elements.push(<ReactMarkdown key={k++}>{mdChunk}</ReactMarkdown>);
      }
    }
    elements.push(parseTableBlock(match[1], k++));
    lastIdx = match.index + match[0].length;
  }

  if (lastIdx < normalized.length) {
    const rest = normalized.slice(lastIdx);
    if (rest.trim()) {
      elements.push(<ReactMarkdown key={k++}>{rest}</ReactMarkdown>);
    }
  }

  return <div className="markdown-body">{elements}</div>;
};
