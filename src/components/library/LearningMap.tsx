'use client';

/**
 * 学习地图（分区地图视图）。
 *
 * 把 16 章按主题分成 4 个区域错落排布，模拟地图的分区感；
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

/**
 * 生成不规则闭合"板块"轮廓。
 * 用 sin 做确定性伪随机，保证服务端与客户端渲染结果一致；
 * 半径在 45~53 波动（圆心 50），形状几乎铺满 100x100 视口，四角带缺口。
 */
function blobPath(seed: number, points = 16): string {
  const rand = (i: number) => {
    const v = Math.sin(seed * 127.1 + i * 311.7) * 43758.5453;
    return v - Math.floor(v);
  };
  const cx = 50;
  const cy = 50;
  const pts: [number, number][] = [];
  for (let i = 0; i < points; i += 1) {
    const ang = (i / points) * Math.PI * 2 - Math.PI / 2;
    const r = 45 + rand(i) * 8;
    pts.push([cx + Math.cos(ang) * r, cy + Math.sin(ang) * r]);
  }
  const mid = (a: [number, number], b: [number, number]): [number, number] => [
    (a[0] + b[0]) / 2,
    (a[1] + b[1]) / 2,
  ];
  const first = mid(pts[pts.length - 1], pts[0]);
  let d = `M ${first[0].toFixed(2)},${first[1].toFixed(2)}`;
  for (let i = 0; i < pts.length; i += 1) {
    const cur = pts[i];
    const nxt = pts[(i + 1) % pts.length];
    const m = mid(cur, nxt);
    d += ` Q ${cur[0].toFixed(2)},${cur[1].toFixed(2)} ${m[0].toFixed(2)},${m[1].toFixed(2)}`;
  }
  return `${d} Z`;
}

type Zone = {
  key: string;
  name: string;
  hint: string;
  accent: string;
  chapters: number[];
  /** 桌面端错落定位：不同列宽 + 不同起始列 + 垂直偏移，形成地形感 */
  layout: string;
  /** 不规则板块轮廓（SVG path，viewBox 100x100） */
  blob: string;
};

const ZONES: Zone[] = [
  {
    key: 'input',
    name: '输入与注入',
    hint: '外部数据进入系统的入口',
    accent: 'var(--accent-red)',
    chapters: [1, 6],
    layout: 'md:col-start-1 md:col-span-5',
    blob: blobPath(1),
  },
  {
    key: 'auth',
    name: '身份与权限',
    hint: '你是谁 → 你能做什么',
    accent: 'var(--accent-orange)',
    chapters: [3, 4],
    layout: 'md:col-start-6 md:col-span-7 md:mt-12',
    blob: blobPath(2),
  },
  {
    key: 'client',
    name: '客户端与信息泄露',
    hint: '浏览器侧的攻击面与数据外流',
    accent: 'var(--accent-cyan)',
    chapters: [2, 8],
    layout: 'md:col-start-1 md:col-span-4 md:mt-3',
    blob: blobPath(3),
  },
  {
    key: 'biz',
    name: '业务与文件',
    hint: '逻辑缺陷 · 资源操作',
    accent: 'var(--accent-green)',
    chapters: [7, 5],
    layout: 'md:col-start-5 md:col-span-4 md:mt-10',
    blob: blobPath(4),
  },
  {
    key: 'trust',
    name: '密码与信任链',
    hint: '算法弱点 · 依赖与供应链',
    accent: 'var(--accent-purple)',
    chapters: [10, 9],
    layout: 'md:col-start-9 md:col-span-4 md:mt-2',
    blob: blobPath(5),
  },
  {
    key: 'host',
    name: '主机与网络',
    hint: '系统层 · 传输层',
    accent: 'var(--accent-red)',
    chapters: [11, 12],
    layout: 'md:col-start-1 md:col-span-5 md:mt-8',
    blob: blobPath(6),
  },
  {
    key: 'frontier',
    name: '新场景前沿',
    hint: '移动 · 云原生 · API · AI',
    accent: 'var(--accent-cyan)',
    chapters: [13, 14, 15, 16],
    layout: 'md:col-start-6 md:col-span-7 md:mt-16',
    blob: blobPath(7),
  },
];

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

      <div
        className="relative rounded-xl border border-[var(--border)] bg-[var(--bg-soft)] p-4 md:p-6"
        style={{
          backgroundImage:
            'linear-gradient(to right, var(--border-soft) 1px, transparent 1px), linear-gradient(to bottom, var(--border-soft) 1px, transparent 1px)',
          backgroundSize: '56px 56px',
        }}
      >
        <div className="grid gap-4 md:grid-cols-12 md:items-start">
        {ZONES.map((zone) => {
          const total = zone.chapters.reduce((n, ch) => n + (byChapter.get(ch)?.length ?? 0), 0);
          return (
            <section
              key={zone.key}
              aria-label={zone.name}
              className={clsx(
                'group relative overflow-hidden p-6 pb-4',
                'transition-colors duration-200 md:p-8 md:pb-6',
                zone.layout
              )}
              style={{ ['--zone' as string]: zone.accent }}
            >
              <svg
                aria-hidden="true"
                className="pointer-events-none absolute inset-0 h-full w-full opacity-100 transition-opacity duration-200 group-hover:opacity-100"
                viewBox="0 0 100 100"
                preserveAspectRatio="none"
              >
                <path
                  d={zone.blob}
                  fill="var(--zone)"
                  fillOpacity={0.07}
                  stroke="var(--zone)"
                  strokeOpacity={0.28}
                  strokeWidth={1}
                  strokeDasharray="5 5"
                  vectorEffect="non-scaling-stroke"
                />
              </svg>
              <header className="relative z-[1] mb-4 flex flex-wrap items-baseline gap-x-2 gap-y-1 opacity-100 transition-opacity duration-200 md:opacity-0 md:group-hover:opacity-100">
                <h3 className="u-eyebrow !mb-0 !text-[11px]" style={{ color: 'var(--zone)' }}>
                  {zone.name}
                </h3>
                <span className="text-[10.5px] text-[var(--text-soft)]">
                  {zone.hint} · {total} 条
                </span>
              </header>

              <ul className="relative z-[1] ml-1 border-l border-dashed border-[var(--border)] pl-4">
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
