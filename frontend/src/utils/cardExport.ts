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

export async function copyTextWithComplianceCheck(txt: string, label: string): Promise<boolean> {
  if (!txt) return false;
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
 * 递归收集并内联关键计算样式，解决 Safari / 部分 Chromium 下 SVG foreignObject 丢失继承样式、字体或 Flex/Grid 错位问题
 * 注意：需先将节点放入目标定宽容器完成排版后再调用，避免把窄视口下的旧像素宽度冻结到导出克隆体中。
 */
function collectComputedStyles(
  source: Element,
  target: Element,
  patches: Array<{ el: HTMLElement; styles: Array<[string, string]> }>,
): void {
  const win = window;
  if (source instanceof HTMLElement && target instanceof HTMLElement) {
    const cs = win.getComputedStyle(source);
    const keyProps = [
      'box-sizing',
      'display',
      'flex',
      'flex-direction',
      'flex-wrap',
      'flex-grow',
      'flex-shrink',
      'justify-content',
      'align-items',
      'align-self',
      'gap',
      'row-gap',
      'column-gap',
      'grid-template-columns',
      'grid-template-rows',
      'width',
      'min-width',
      'max-width',
      'min-height',
      'max-height',
      'padding',
      'margin',
      'background',
      'background-color',
      'background-image',
      'color',
      'font-family',
      'font-size',
      'font-weight',
      'font-variant-numeric',
      'font-feature-settings',
      'line-height',
      'letter-spacing',
      'text-align',
      'text-rendering',
      'text-transform',
      'text-decoration',
      'vertical-align',
      'border',
      'border-top',
      'border-right',
      'border-bottom',
      'border-left',
      'border-radius',
      'border-collapse',
      'border-spacing',
      'box-shadow',
      'overflow',
      'white-space',
      'word-break',
      'opacity',
    ];
    const styles: Array<[string, string]> = [];
    for (const prop of keyProps) {
      const val = cs.getPropertyValue(prop);
      if (val) {
        styles.push([prop, val]);
      }
    }
    patches.push({ el: target, styles });
  } else if (source instanceof SVGElement && target instanceof SVGElement) {
    const cs = win.getComputedStyle(source);
    const styles: Array<[string, string]> = [];
    for (const prop of ['width', 'height', 'display', 'overflow']) {
      const val = cs.getPropertyValue(prop);
      if (val) {
        styles.push([prop, val]);
      }
    }
    patches.push({ el: target as unknown as HTMLElement, styles });
  }

  const srcChildren = Array.from(source.children);
  const tgtChildren = Array.from(target.children);
  for (let i = 0; i < srcChildren.length && i < tgtChildren.length; i += 1) {
    collectComputedStyles(srcChildren[i], tgtChildren[i], patches);
  }
}

function inlineComputedStyles(source: Element, target: Element): void {
  const patches: Array<{ el: HTMLElement; styles: Array<[string, string]> }> = [];
  collectComputedStyles(source, target, patches);
  for (const { el, styles } of patches) {
    for (const [prop, val] of styles) {
      el.style?.setProperty(prop, val);
    }
  }
}

export interface ExportCardPngOptions {
  elementId: string;
  filename: string;
  copyToClipboard?: boolean;
  cardLabel?: string;
  fixedWidth?: number;
  scale?: number;
  onFallback?: () => void;
}

export async function exportCardElementToPng(opts: ExportCardPngOptions): Promise<boolean> {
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
    clone.style.margin = '0';
    clone.style.boxSizing = 'border-box';
    clone.style.width = `${w}px`;
    clone.style.minWidth = `${w}px`;
    clone.style.maxWidth = `${w}px`;
    clone.style.boxShadow = 'none';
    clone.setAttribute('xmlns', 'http://www.w3.org/1999/xhtml');

    // 先在 750px 离屏定宽容器中完成真实排版，再内联计算样式与测量高度，消除视口窄于 750px 时的右侧留白问题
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

    inlineComputedStyles(clone, clone);

    const measuredRect = clone.getBoundingClientRect();
    const h = Math.max(120, Math.ceil(measuredRect.height || clone.scrollHeight || el.getBoundingClientRect().height));

    document.body.removeChild(sandboxHost);
    sandboxHost = null;

    const serialized = new XMLSerializer().serializeToString(clone);
    const svgStr = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><foreignObject x="0" y="0" width="${w}" height="${h}">${serialized}</foreignObject></svg>`;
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

    const safeFile = filename.endsWith('.png') ? filename : `${filename}.png`;
    if (copyToClipboard && navigator.clipboard && (window as any).ClipboardItem) {
      try {
        await navigator.clipboard.write([new (window as any).ClipboardItem({ 'image/png': blob })]);
        message.success(`高清${cardLabel}（${w * exportScale}px）已复制到剪贴板，直接在微信对话框按 Command+V 即可发送！`);
        return true;
      } catch {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = safeFile;
        a.click();
        URL.revokeObjectURL(url);
        message.info(`当前浏览器限制直接写入图片剪贴板，已为您自动下载高清 PNG：${safeFile}`);
        return true;
      }
    }

    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = safeFile;
    a.click();
    URL.revokeObjectURL(url);
    message.success(`已下载高清对客长图（${w * exportScale}px）：${safeFile}`);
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
