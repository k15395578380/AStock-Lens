import React, { useEffect, useRef } from 'react';
import * as echarts from 'echarts/core';
import {
  BarChart,
  CandlestickChart,
  GaugeChart,
  LineChart,
  PieChart,
  RadarChart,
  ScatterChart,
} from 'echarts/charts';
import {
  AxisPointerComponent,
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  MarkPointComponent,
  RadarComponent,
  TitleComponent,
  TooltipComponent,
  VisualMapComponent,
} from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';

echarts.use([
  LineChart,
  BarChart,
  CandlestickChart,
  GaugeChart,
  RadarChart,
  PieChart,
  ScatterChart,
  GridComponent,
  RadarComponent,
  TitleComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomComponent,
  MarkAreaComponent,
  MarkLineComponent,
  MarkPointComponent,
  AxisPointerComponent,
  VisualMapComponent,
  CanvasRenderer,
]);

export interface ReactEChartProps {
  option: any;
  style?: React.CSSProperties;
  className?: string;
  notMerge?: boolean;
  lazyUpdate?: boolean;
}

const ReactEChart: React.FC<ReactEChartProps> = ({
  option,
  style,
  className,
  notMerge = false,
  lazyUpdate = false,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const instanceRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const chart = echarts.init(el);
    instanceRef.current = chart;

    const ro = new ResizeObserver(() => {
      if (!chart.isDisposed()) {
        try {
          chart.resize();
        } catch {
          // ignore transient resize errors during unmount
        }
      }
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      if (!chart.isDisposed()) {
        chart.dispose();
      }
      instanceRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = instanceRef.current;
    if (!chart || chart.isDisposed() || !option) return;
    try {
      chart.setOption(option, { notMerge, lazyUpdate });
    } catch (err) {
      console.error('[ReactEChart] setOption failed:', err);
    }
  }, [option, notMerge, lazyUpdate]);

  return <div ref={containerRef} className={className} style={{ width: '100%', height: 300, ...style }} />;
};

export default ReactEChart;
