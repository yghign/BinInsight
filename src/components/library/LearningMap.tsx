'use client';

/**
 * 学习地图（拼图式分区地图视图）。
 *
 * 把 16 章按主题分成 7 块，用紧密咬合的不规则多边形拼成一整幅图——
 * 相邻块共享同一组边界顶点，因此没有缝隙也没有重叠，像省份拼图。
 * ch0「漏洞分类概览」单独作为顶部图例/起点卡片。
 * 点击章节节点就地展开该章条目，支持多个同时展开。
 *
 * 约束：颜色一律走 CSS 变量（站点有明暗主题）；不引入额外依赖。
 */
import { useState } from 'react';
import Link from 'next/link';
import clsx from 'clsx';
import type { LibraryListItem } from '@/data/library/types';
import { CHAPTER_NAMES } from '@/data/library';

type Pt = [number, number];

type Zone = {
  key: string;
  name: string;
  hint: string;
  accent: string;
  chapters: number[];
  /** 桌面端网格定位 */
  layout: string;
  /**
   * 多边形顶点（viewBox 1200×1600）。
   * 相邻块共用同一组点（一段正向、一段反向），保证严格无缝拼接。
   */
  pts: Pt[];
};

const ZONES: Zone[] = [
  {
    key: 'input',
    name: '输入与注入',
    hint: '外部数据进入系统的入口',
    accent: 'var(--accent-red)',
    chapters: [1, 6],
    layout: 'md:col-start-1 md:col-span-5',
    pts: [
      [0, 0], [200, 50], [500, 0], [550, 140], [460, 290], [500, 430],
      [300, 530], [150, 480], [0, 430], [14, 215],
    ],
  },
  {
    key: 'auth',
    name: '身份与权限',
    hint: '你是谁 → 你能做什么',
    accent: 'var(--accent-orange)',
    chapters: [3, 4],
    layout: 'md:col-start-6 md:col-span-7 md:mt-12',
    pts: [
      [500, 0], [800, 45], [1200, 0], [1186, 240], [1200, 470],
      [1050, 435], [900, 530], [750, 440], [600, 545], [500, 430],
      [460, 290], [550, 140],
    ],
  },
  {
    key: 'client',
    name: '客户端与信息泄露',
    hint: '浏览器侧的攻击面与数据外流',
    accent: 'var(--accent-cyan)',
    chapters: [2, 8],
    layout: 'md:col-start-1 md:col-span-3 md:mt-2',
    pts: [
      [0, 430], [150, 480], [300, 530], [255, 700], [345, 890], [300, 1040],
      [150, 1050], [0, 1140], [12, 780],
    ],
  },
  {
    key: 'biz',
    name: '业务与文件',
    hint: '逻辑缺陷 · 资源操作',
    accent: 'var(--accent-green)',
    chapters: [7, 5],
    layout: 'md:col-start-4 md:col-span-3 md:mt-16',
    pts: [
      [300, 530], [500, 430], [600, 545], [650, 730], [555, 920], [600, 1035],
      [500, 1090], [400, 1150], [300, 1040], [345, 890], [255, 700],
    ],
  },
  {
    key: 'trust',
    name: '密码与信任链',
    hint: '算法弱点 · 依赖与供应链',
    accent: 'var(--accent-purple)',
    chapters: [10, 9],
    layout: 'md:col-start-7 md:col-span-6 md:mt-4',
    pts: [
      [600, 545], [750, 440], [900, 530], [1050, 435], [1200, 470],
      [1186, 760], [1200, 1120],
      [1050, 1130], [900, 1040], [750, 1140], [600, 1035],
      [555, 920], [650, 730],
    ],
  },
  {
    key: 'host',
    name: '主机与网络',
    hint: '系统层 · 传输层',
    accent: 'var(--accent-red)',
    chapters: [11, 12],
    layout: 'md:col-start-1 md:col-span-4 md:mt-10',
    pts: [
      [0, 1140], [150, 1050], [300, 1040], [400, 1150],
      [345, 1300], [455, 1440], [400, 1600],
      [200, 1550], [0, 1600], [10, 1370],
    ],
  },
  {
    key: 'frontier',
    name: '新场景前沿',
    hint: '移动 · 云原生 · API · AI',
    accent: 'var(--accent-cyan)',
    chapters: [13, 14, 15, 16],
    layout: 'md:col-start-5 md:col-span-8 md:mt-24',
    pts: [
      [400, 1150], [500, 1090], [600, 1035], [750, 1140], [900, 1040], [1050, 1130], [1200, 1120],
      [1186, 1360], [1200, 1600],
      [1000, 1590], [700, 1540], [400, 1600],
      [455, 1440], [345, 1300],
    ],
  },
];

/**
 * 把点序列变成平滑闭合曲线：每段用二次贝塞尔，控制点是原顶点，
 * 端点是相邻顶点的中点。这样轮廓是连续曲线而非折线。
 * 相邻块共享同一段点序列（正反各一次）时，生成的曲线几何完全重合，
 * 因此平滑之后依然严格无缝。
 */
function smoothPath(pts: Pt[]): string {
  const n = pts.length;
  if (n < 3) return '';
  const mid = (a: Pt, b: Pt): Pt => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  const start = mid(pts[n - 1], pts[0]);
  let d = `M ${start[0].toFixed(1)},${start[1].toFixed(1)}`;
  for (let i = 0; i < n; i += 1) {
    const cur = pts[i];
    const m = mid(cur, pts[(i + 1) % n]);
    d += ` Q ${cur[0]},${cur[1]} ${m[0].toFixed(1)},${m[1].toFixed(1)}`;
  }
  return `${d} Z`;
}

export default function LearningMap({ items }: { items: LibraryListItem[] }) {
  const [open, setOpen] = useState<Set<number>>(() => new Set());

  const byChapter = new Map<number, LibraryListItem[]>();
  for (const item of items) {
    const arr = byChapter.get(item.chapter) ?? [];
    arr.push(item);
    byChapter.set(item.chapter, arr);
  }

  const overview = items.find((i) => i.chapter === 0);

  const toggle = (ch: number) => {
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(ch)) next.delete(ch);
      else next.add(ch);
      return next;
    });
  };

  return (
    <div>
      {overview && (
        <Link
          href={`/library/${overview.id}`}
          className="u-panel u-panel-hover mb-5 inline-flex items-center gap-3 px-4 py-2.5"
        >
          <span className="u-eyebrow !mb-0">图例 · 起点</span>
          <span className="text-[13px] font-medium text-[var(--text)]">{overview.title}</span>
          <span aria-hidden="true" className="text-[11px] text-[var(--text-soft)]">
            →
          </span>
        </Link>
      )}

      <div className="relative left-1/2 w-screen -translate-x-1/2 overflow-hidden p-3 md:p-5">
        {/* 拼接曲线：相邻块共享点序列，严格无缝；feDisplacementMap 加手绘抖动 */}
        <svg
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 h-full w-full"
          viewBox="0 0 1200 1600"
          preserveAspectRatio="none"
        >
          <defs>
            {/* userSpaceOnUse 让所有块共用同一噪声场，位移一致才不会裂开 */}
            <filter
              id="map-sketch"
              filterUnits="userSpaceOnUse"
              primitiveUnits="userSpaceOnUse"
              x="0"
              y="0"
              width="1200"
              height="1600"
            >
              <feTurbulence type="fractalNoise" baseFrequency="0.012" numOctaves="3" seed="11" result="noise" />
              <feDisplacementMap in="SourceGraphic" in2="noise" scale="9" xChannelSelector="R" yChannelSelector="G" />
            </filter>
          </defs>
          <g filter="url(#map-sketch)">
            {ZONES.map((zone) => (
              <path
                key={zone.key}
                d={smoothPath(zone.pts)}
                strokeWidth={1.2}
                strokeLinejoin="round"
                vectorEffect="non-scaling-stroke"
                style={{ fill: zone.accent, fillOpacity: 0.09, stroke: 'var(--text-soft)' }}
              />
            ))}
          </g>
        </svg>

        <div className="relative z-[1] grid gap-4 md:grid-cols-12 md:items-start">
          {ZONES.map((zone) => {
            const total = zone.chapters.reduce((n, ch) => n + (byChapter.get(ch)?.length ?? 0), 0);
            return (
              <section
                key={zone.key}
                aria-label={zone.name}
                className={clsx('group relative p-6 pb-4 md:p-8 md:pb-6', zone.layout)}
                style={{ ['--zone' as string]: zone.accent }}
              >
                <header className="mb-4 flex flex-wrap items-baseline gap-x-2 gap-y-1 opacity-100 transition-opacity duration-200 md:opacity-0 md:group-hover:opacity-100">
                  <h3 className="u-eyebrow !mb-0 !text-[11px]" style={{ color: 'var(--zone)' }}>
                    {zone.name}
                  </h3>
                  <span className="text-[10.5px] text-[var(--text-soft)]">
                    {zone.hint} · {total} 条
                  </span>
                </header>

                <ul className="relative ml-1 border-l border-dashed border-[var(--border)] pl-4">
                  {zone.chapters.map((ch) => {
                    const entries = byChapter.get(ch) ?? [];
                    const has = entries.length > 0;
                    const isOpen = open.has(ch);
                    const panelId = `map-ch-${ch}`;
                    return (
                      <li key={ch} className="relative">
                        <span
                          aria-hidden="true"
                          className="absolute -left-4 top-[21px] h-2.5 w-2.5 rounded-full border-2"
                          style={{
                            borderColor: has ? 'var(--zone)' : 'var(--border-soft)',
                            background: 'var(--bg)',
                          }}
                        />
                        <button
                          type="button"
                          onClick={() => toggle(ch)}
                          disabled={!has}
                          aria-expanded={has ? isOpen : undefined}
                          aria-controls={has ? panelId : undefined}
                          className={clsx(
                            'flex w-full items-center gap-3 rounded-md px-3 py-2.5 text-left transition-colors',
                            has
                              ? 'hover:bg-[var(--bg-hover)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--brand-500)]'
                              : 'cursor-not-allowed opacity-50'
                          )}
                        >
                          <span className="font-mono text-[11.5px] tabular-nums text-[var(--text-soft)]">
                            {String(ch).padStart(2, '0')}
                          </span>
                          <span className="min-w-0 flex-1 truncate text-[14px] font-medium text-[var(--text)]">
                            {CHAPTER_NAMES[ch]}
                          </span>
                          <span className="flex-shrink-0 text-[11.5px] tabular-nums text-[var(--text-soft)]">
                            {has ? `${entries.length} 条` : '整理中'}
                          </span>
                          {has && (
                            <span
                              aria-hidden="true"
                              className={clsx(
                                'flex-shrink-0 text-[9px] text-[var(--text-soft)] transition-transform duration-200',
                                isOpen && 'rotate-90'
                              )}
                            >
                              ▶
                            </span>
                          )}
                        </button>

                        {has && (
                          <div
                            id={panelId}
                            className={clsx(
                              'grid transition-[grid-template-rows] duration-300 ease-out',
                              isOpen ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]'
                            )}
                          >
                            <div className="overflow-hidden">
                              <ul className="mb-1 ml-2 space-y-0.5 border-l border-[var(--border-soft)] pl-3">
                                {entries.map((e) => (
                                  <li key={e.id}>
                                    <Link
                                      href={`/library/${e.id}`}
                                      className="block rounded px-2 py-1 text-[12px] leading-snug text-[var(--brand-500)] transition-colors hover:bg-[var(--bg-hover)] hover:underline"
                                    >
                                      {e.title}
                                    </Link>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </section>
            );
          })}
        </div>
      </div>
    </div>
  );
}
