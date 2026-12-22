import { useEffect, useMemo, useState } from 'react';
import type { NearbyHotelOption } from './types';

interface NearbyPinMapProps {
  hotels: NearbyHotelOption[];
  activeId: string | null;
  onHover: (id: string | null) => void;
}

type PinPoint = {
  hotel: NearbyHotelOption;
  x: number;
  y: number;
};

const W = 640;
const H = 262;
const CX = W / 2;
const CY = 142;
const R_MIN = 48;
const R_MAX = 152;

function distanceLabel(meters: number): string {
  if (!Number.isFinite(meters) || meters <= 0) {
    return '—';
  }
  return meters >= 1000 ? `${(meters / 1000).toFixed(1)}km` : `${Math.round(meters)}m`;
}

/** 整数计数动效：新车/新结果出现时把「N 个位置」从 0 拉到 N，尊重 reduced-motion。 */
function useCountUp(target: number, duration = 520): number {
  const [value, setValue] = useState(0);
  useEffect(() => {
    const reduce =
      typeof window !== 'undefined'
      && typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduce || target <= 0) {
      setValue(target);
      return;
    }
    let raf = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      setValue(Math.round(eased * target));
      if (t < 1) {
        raf = requestAnimationFrame(tick);
      }
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target, duration]);
  return value;
}

/**
 * 周边候选「分布示意」图（非真实地理地图）：数据层只有直线距离、没有经纬度，
 * 因此按直线距离归一化到环形半径、以黄金角布点。渲染零真实酒店文本、零金额，
 * 与下方 nearby-hotel-row 通过 activeId 双向悬停联动。
 */
export default function NearbyPinMap({ hotels, activeId, onHover }: NearbyPinMapProps) {
  const count = useCountUp(hotels.length);

  const points = useMemo<PinPoint[]>(() => {
    const n = hotels.length;
    if (n === 0) {
      return [];
    }
    const maxDist = Math.max(
      1,
      ...hotels.map((h) => (Number.isFinite(h.straight_line_meters) ? h.straight_line_meters : 0)),
    );
    return hotels.map((hotel, index) => {
      const dist = Number.isFinite(hotel.straight_line_meters) ? hotel.straight_line_meters : 0;
      const ratio = Math.min(1, dist / maxDist);
      const radius = R_MIN + ratio * (R_MAX - R_MIN);
      const angle = -Math.PI / 2 + (index * 2 * Math.PI) / n + 0.35;
      const x = CX + Math.cos(angle) * radius * 1.16;
      const y = CY + Math.sin(angle) * radius * 0.82;
      return { hotel, x, y };
    });
  }, [hotels]);

  if (hotels.length === 0) {
    return null;
  }

  return (
    <figure className="nearby-pinmap" aria-label="周边候选分布示意">
      <div className="pinmap-head">
        <strong>周边分布示意</strong>
        <span className="pinmap-count">共 <b>{count}</b> 个位置</span>
      </div>
      <div className="pinmap-hint">圆点按直线距离示意分布，越靠外越远；悬停圆点可与下方列表联动。</div>
      <svg className="pinmap-svg" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="周边候选分布示意图">
        <circle className="ring" cx={CX} cy={CY} r={R_MIN} />
        <circle className="ring" cx={CX} cy={CY} r={(R_MIN + R_MAX) / 2} />
        <circle className="ring" cx={CX} cy={CY} r={R_MAX} />
        <circle className="hub-halo" cx={CX} cy={CY} r={16} />
        <circle className="hub" cx={CX} cy={CY} r={5.5} />
        <text className="hub-label" x={CX} y={CY + 30} textAnchor="middle">目的地</text>
        {points.map(({ hotel, x, y }) => {
          const matched = hotel.source_match === 'matched';
          const active = activeId === hotel.id;
          return (
            <g
              key={hotel.id}
              className={`pin${matched ? ' is-matched' : ''}${active ? ' is-active' : ''}`}
              transform={`translate(${x.toFixed(1)} ${y.toFixed(1)})`}
              tabIndex={0}
              role="img"
              aria-label={`候选位置，直线距离约 ${distanceLabel(hotel.straight_line_meters)}${matched ? '，可核验' : ''}`}
              onMouseEnter={() => onHover(hotel.id)}
              onMouseLeave={() => onHover(null)}
              onFocus={() => onHover(hotel.id)}
              onBlur={() => onHover(null)}
            >
              <circle className="pin-dot" r={active ? 8.5 : 6} />
              <text className="pin-dist" y={-14}>{distanceLabel(hotel.straight_line_meters)}</text>
            </g>
          );
        })}
      </svg>
    </figure>
  );
}
