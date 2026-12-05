// Thin React wrapper over a tree-shaken echarts/core bundle. Handles init,
// option updates, container resize, and dispose. Charts import only from
// this module so the echarts manualChunk stays a single lazy bundle.

import { useEffect, useEffectEvent, useRef } from 'react';
import * as echarts from 'echarts/core';
import {
  BarChart,
  CustomChart,
  HeatmapChart,
  LineChart,
  PieChart,
  ScatterChart,
} from 'echarts/charts';
import {
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  TooltipComponent,
  VisualMapComponent,
} from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import type { EChartsCoreOption, ECharts } from 'echarts/core';
import { cn } from '@/lib/cn';

echarts.use([
  BarChart,
  CustomChart,
  HeatmapChart,
  LineChart,
  PieChart,
  ScatterChart,
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkAreaComponent,
  MarkLineComponent,
  TooltipComponent,
  VisualMapComponent,
  CanvasRenderer,
]);

interface EChartProps {
  option: EChartsCoreOption;
  className?: string;
  // Re-render from scratch when option identity changes (default merges)
  notMerge?: boolean;
  onReady?: (chart: ECharts) => void;
  /**
   * Text alternative for the graphic. When set, the canvas container becomes
   * role="img" with this label, so assistive tech announces what the chart is
   * instead of nothing at all.
   *
   * ECharts' own aria component (AriaComponent, verified against echarts@6)
   * is deliberately NOT registered: it writes its generated description onto
   * this very element on every render — `zr.dom` IS this container — so it
   * would overwrite the label React manages here, and it can only emit one
   * flat, truncated string rather than a semantic list of the data points.
   */
  ariaLabel?: string;
}

// ECharts animates on its own clock, so the stylesheet's reduced-motion rule never reaches a chart: honour the
// preference here, and a chart is drawn in its final state straight away.
function prefersReducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export function EChart({ option, className, notMerge = true, onReady, ariaLabel }: EChartProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<ECharts | null>(null);
  // An effect event, so the init effect below calls the onReady of the
  // render that commits it without re-initialising when the callback changes.
  const notifyReady = useEffectEvent((chart: ECharts) => onReady?.(chart));

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const chart = echarts.init(el);
    chartRef.current = chart;
    notifyReady(chart);

    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(el);
    return () => {
      observer.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    chartRef.current?.setOption(prefersReducedMotion() ? { ...option, animation: false } : option, {
      notMerge,
    });
  }, [option, notMerge]);

  return (
    <div
      ref={containerRef}
      className={cn('h-64 w-full', className)}
      role={ariaLabel ? 'img' : undefined}
      aria-label={ariaLabel}
    />
  );
}
