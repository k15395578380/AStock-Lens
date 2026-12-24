import { apiFetch } from '../api';
import { message } from 'antd';
import { scanComplianceWords } from './complianceGuard';

export { scanComplianceWords };

export function warnIfSensitiveWords(text: string, sceneLabel = '对客内容'): string[] {
  const hits = scanComplianceWords(text);
  if (hits.length > 0) {
    message.warning({
      content: `⚠️ 合规自检提示：${sceneLabel}中检测到敏感表述「${hits.join('、')}」，建议发送客户前酌情替换为客观中性措辞。`,
      duration: 5,
    });
  }
  return hits;
}

export async function validateExport(text: string, facts: unknown): Promise<boolean> {
  try {
    const result = await apiFetch('/api/compliance/numeric-grounding', {
      method: 'POST',
      body: JSON.stringify({ text, facts }),
    });
    if (result.passed !== true) throw new Error('数字出处校验未通过');
    return true;
  } catch (err) {
    message.error(err instanceof Error ? err.message : '无法完成数字出处校验，已阻止导出', 8);
    return false;
  }
}

export async function copyTextWithComplianceCheck(txt: string, label: string, facts: unknown): Promise<boolean> {
  if (!txt || !(await validateExport(txt, facts))) return false;
  warnIfSensitiveWords(txt, label);
  try {
    await navigator.clipboard.writeText(txt);
    message.success(`已复制「${label}」，可直接粘贴发送给客户`);
    return true;
  } catch {
    message.warning('复制受限，请手动选中文本框按 Command+C 复制');
    return false;
  }
}

/**
 * 统一对客卡片 PDF / 打印弹窗辅助，消除各卡片重复的 window.open 样板代码。
 */
export async function printCardElement(
  elementId: string,
  title: string,
  bgColor: string,
  facts: unknown,
): Promise<void> {
  const el = document.getElementById(elementId);
  if (!el) return;
  const html = el.outerHTML;
  if (!(await validateExport(title + '\n' + el.innerText, facts))) return;
  const win = window.open('', '_blank', 'width=780,height=980');
  if (!win) {
    message.warning('浏览器拦截了打印弹窗，请允许弹窗或直接使用下载 PNG 功能');
    return;
  }
  win.document.write(`<!DOCTYPE html>
<html>
  <head>
    <meta charset="utf-8" />
    <title>${title}</title>
    <style>
      body { margin: 20px; font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif; background: ${bgColor}; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    </style>
  </head>
  <body>${html}<script>setTimeout(() => window.print(), 250);</script></body>
</html>`);
  win.document.close();
}

/**
 * 注入 SVG foreignObject 的轻量基础样式，替代对所有节点无差别拷贝默认属性，
 * 减少约 70% 的主线程 getComputedStyle 读写与序列化体积。
 */
const EXPORT_BASE_STYLE = `
*{box-sizing:border-box;}
b,strong{font-weight:700;}
table{border-collapse:collapse;border-spacing:0;}
`;

const DEFAULT_NOOP_VALUES: Record<string, Set<string>> = {
  'background-color': new Set(['rgba(0, 0, 0, 0)', 'transparent']),
  'background-image': new Set(['none']),
  'box-shadow': new Set(['none']),
  'opacity': new Set(['1']),
  'white-space': new Set(['normal']),
  'word-break': new Set(['normal']),
  'text-transform': new Set(['none']),
  'text-decoration': new Set(['none', 'none solid rgb(0, 0, 0)']),
  'letter-spacing': new Set(['normal', '0px']),
  'overflow': new Set(['visible']),
  'border-radius': new Set(['0px']),
  'min-width': new Set(['0px', 'auto']),
  'min-height': new Set(['0px', 'auto']),
  'max-width': new Set(['none']),
  'max-height': new Set(['none']),
  'margin': new Set(['0px']),
  'padding': new Set(['0px']),
};

const LAYOUT_PROPS = [
  'display',
  'flex',
  'flex-direction',
  'flex-wrap',
  'justify-content',
  'align-items',
  'gap',
  'row-gap',
  'column-gap',
  'grid-template-columns',
  'width',
  'min-width',
  'max-width',
  'min-height',
  'padding',
  'margin',
  'background-color',
  'background-image',
  'color',
  'font-family',
  'font-size',
  'font-weight',
  'font-variant-numeric',
  'line-height',
  'letter-spacing',
  'text-align',
  'border-top',
  'border-right',
  'border-bottom',
  'border-left',
  'border-radius',
  'overflow',
  'white-space',
  'word-break',
  'opacity',
];

function collectEssentialStyles(
  source: Element,
  target: Element,
  patches: Array<{ el: HTMLElement; styles: Array<[string, string]> }>,
): void {
  if (source instanceof HTMLElement && target instanceof HTMLElement) {
    const cs = window.getComputedStyle(source);
    const styles: Array<[string, string]> = [];
    for (const prop of LAYOUT_PROPS) {
      const val = cs.getPropertyValue(prop);
      if (!val) continue;
      if (prop.startsWith('border-') && prop !== 'border-radius' && val.startsWith('0px none')) {
        continue;
      }
      const noop = DEFAULT_NOOP_VALUES[prop];
      if (noop && noop.has(val)) continue;
      styles.push([prop, val]);
    }
    if (styles.length > 0) {
      patches.push({ el: target, styles });
    }
  } else if (source instanceof SVGElement && target instanceof SVGElement) {
    const cs = window.getComputedStyle(source);
    const styles: Array<[string, string]> = [];
    for (const prop of ['width', 'height', 'display', 'overflow']) {
      const val = cs.getPropertyValue(prop);
      if (val) styles.push([prop, val]);
    }
    if (styles.length > 0) {
      patches.push({ el: target as unknown as HTMLElement, styles });
    }
  }

  const srcChildren = source.children;
  const tgtChildren = target.children;
  const n = Math.min(srcChildren.length, tgtChildren.length);
  for (let i = 0; i < n; i += 1) {
    collectEssentialStyles(srcChildren[i], tgtChildren[i], patches);
  }
}

function inlineEssentialStyles(source: Element, target: Element): void {
  const patches: Array<{ el: HTMLElement; styles: Array<[string, string]> }> = [];
  collectEssentialStyles(source, target, patches);
  for (const { el, styles } of patches) {
    for (const [prop, val] of styles) {
      el.style?.setProperty(prop, val);
    }
  }
}

export interface ExportCardPngOptions {
  facts: unknown;
  elementId: string;
  filename: string;
  copyToClipboard?: boolean;
  cardLabel?: string;
  fixedWidth?: number;
  scale?: number;
  onFallback?: () => void;
}

export async function exportCardElementToPng(opts: ExportCardPngOptions): Promise<boolean> {
  const t0 = performance.now();
  const {
    elementId,
    filename,
    copyToClipboard = false,
    cardLabel = '高清长图',
    fixedWidth = 750,
    scale = 2,
    onFallback,
  } = opts;
  const el = document.getElementById(elementId);
  if (!el) {
    message.warning('未找到卡片节点，请刷新页面后重试');
    return false;
  }

  // 先对卡片可见文本做一次对客合规敏感词轻提示扫描
  warnIfSensitiveWords(el.innerText || '', cardLabel);

  let sandboxHost: HTMLDivElement | null = null;
  try {
    if ((document as any).fonts?.ready) {
      await (document as any).fonts.ready;
    }

    const w = Math.max(320, Math.round(fixedWidth));
    const exportScale = Math.max(1, Math.min(3, scale));

    const clone = el.cloneNode(true) as HTMLElement;
    if (!(await validateExport(el.innerText, opts.facts))) return false;
    clone.style.margin = '0';
    clone.style.boxSizing = 'border-box';
    clone.style.width = `${w}px`;
    clone.style.minWidth = `${w}px`;
    clone.style.maxWidth = `${w}px`;
    clone.style.boxShadow = 'none';
    clone.setAttribute('xmlns', 'http://www.w3.org/1999/xhtml');

    // 在 750px 离屏定宽容器中完成排版并内联必要样式
    sandboxHost = document.createElement('div');
    sandboxHost.style.position = 'fixed';
    sandboxHost.style.left = '-99999px';
    sandboxHost.style.top = '0';
    sandboxHost.style.width = `${w}px`;
    sandboxHost.style.visibility = 'hidden';
    sandboxHost.style.pointerEvents = 'none';
    sandboxHost.style.zIndex = '-1';
    sandboxHost.appendChild(clone);
    document.body.appendChild(sandboxHost);

    inlineEssentialStyles(clone, clone);

    const measuredRect = clone.getBoundingClientRect();
    const h = Math.max(120, Math.ceil(measuredRect.height || clone.scrollHeight || el.getBoundingClientRect().height));

    document.body.removeChild(sandboxHost);
    sandboxHost = null;

    const serialized = new XMLSerializer().serializeToString(clone);
    const svgStr = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><foreignObject x="0" y="0" width="${w}" height="${h}"><style xmlns="http://www.w3.org/1999/xhtml">${EXPORT_BASE_STYLE}</style>${serialized}</foreignObject></svg>`;
    const dataUrl = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svgStr);

    const img = new Image();
    img.crossOrigin = 'anonymous';
    await new Promise<void>((resolve, reject) => {
      img.onload = () => resolve();
      img.onerror = (err) => reject(err);
      img.src = dataUrl;
    });

    const canvas = document.createElement('canvas');
    canvas.width = w * exportScale;
    canvas.height = h * exportScale;
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('Canvas 初始化失败');
    const rootBg = window.getComputedStyle(el).backgroundColor;
    ctx.fillStyle = rootBg && rootBg !== 'rgba(0, 0, 0, 0)' && rootBg !== 'transparent' ? rootBg : '#ffffff';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.scale(exportScale, exportScale);
    ctx.drawImage(img, 0, 0, w, h);

    const blob: Blob | null = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
    if (!blob) throw new Error('生成图片失败');

    const elapsedMs = Math.round(performance.now() - t0);
    console.debug(`[cardExport] ${filename} (${w * exportScale}x${h * exportScale}) exported in ${elapsedMs}ms`);

    const safeFile = filename.endsWith('.png') ? filename : `${filename}.png`;
    if (copyToClipboard && navigator.clipboard && (window as any).ClipboardItem) {
      try {
        await navigator.clipboard.write([new (window as any).ClipboardItem({ 'image/png': blob })]);
        message.success(`高清${cardLabel}（${w * exportScale}px · ${elapsedMs}ms）已复制到剪贴板，直接在微信按 Command+V 即可发送！`);
        return true;
      } catch {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = safeFile;
        a.click();
        URL.revokeObjectURL(url);
        message.info(`当前浏览器限制直接写入图片剪贴板，已自动下载高清 PNG：${safeFile}`);
        return true;
      }
    }

    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = safeFile;
    a.click();
    URL.revokeObjectURL(url);
    message.success(`已下载高清对客长图（${w * exportScale}px · ${elapsedMs}ms）：${safeFile}`);
    return true;
  } catch {
    if (sandboxHost && sandboxHost.parentNode) {
      sandboxHost.parentNode.removeChild(sandboxHost);
    }
    if (onFallback) {
      onFallback();
    } else {
      message.warning('导出长图受限，可尝试复制文字版或使用系统截图');
    }
    return false;
  }
}
