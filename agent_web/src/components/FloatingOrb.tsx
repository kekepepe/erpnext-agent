import React, { useEffect, useRef, useState } from "react";

interface FloatingOrbProps {
  badgeCount?: number;
  onOpenDrawer: () => void;
}

const ORB_SIZE = 56;
const STORAGE_KEY = "agent_web_orb_pos_v2";

export const FloatingOrb: React.FC<FloatingOrbProps> = ({ badgeCount = 0, onOpenDrawer }) => {
  const [side, setSide] = useState<"left" | "right">("right");
  const [top, setTop] = useState<number>(() =>
    typeof window !== "undefined" ? Math.max(120, Math.round(window.innerHeight * 0.68)) : 420,
  );
  const [tucked, setTucked] = useState<boolean>(true);
  const [dragging, setDragging] = useState(false);
  const [dragPos, setDragPos] = useState<{ left: number; top: number } | null>(null);

  const dragMeta = useRef({ active: false, moved: false, startX: 0, startY: 0, startLeft: 0, startTop: 0 });
  const wrapRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const p = JSON.parse(raw);
      if (p.side === "left" || p.side === "right") setSide(p.side);
      if (typeof p.top === "number") setTop(Math.min(Math.max(64, p.top), window.innerHeight - 90));
      if (typeof p.tucked === "boolean") setTucked(p.tucked);
    } catch {
      // Ignore storage error
    }
  }, []);

  const persist = (nextSide: "left" | "right", nextTop: number, nextTucked: boolean) => {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ side: nextSide, top: nextTop, tucked: nextTucked }));
    } catch {
      // Ignore
    }
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLButtonElement>) => {
    if (e.button !== 0 || !wrapRef.current) return;
    const rect = wrapRef.current.getBoundingClientRect();
    dragMeta.current = {
      active: true,
      moved: false,
      startX: e.clientX,
      startY: e.clientY,
      startLeft: rect.left,
      startTop: rect.top,
    };
    e.currentTarget.setPointerCapture(e.pointerId);
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLButtonElement>) => {
    if (!dragMeta.current.active) return;
    const dx = e.clientX - dragMeta.current.startX;
    const dy = e.clientY - dragMeta.current.startY;
    if (!dragMeta.current.moved && Math.hypot(dx, dy) < 6) return;
    dragMeta.current.moved = true;
    setDragging(true);
    const nextLeft = Math.min(Math.max(0, dragMeta.current.startLeft + dx), window.innerWidth - ORB_SIZE);
    const nextTop = Math.min(Math.max(56, dragMeta.current.startTop + dy), window.innerHeight - ORB_SIZE - 16);
    setDragPos({ left: Math.round(nextLeft), top: Math.round(nextTop) });
  };

  const handlePointerEnd = (e: React.PointerEvent<HTMLButtonElement>) => {
    if (!dragMeta.current.active) return;
    const wasMoved = dragMeta.current.moved;
    dragMeta.current.active = false;
    setDragging(false);
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      // Ignore
    }

    if (wasMoved && dragPos) {
      const centerX = dragPos.left + ORB_SIZE / 2;
      const nextSide: "left" | "right" = centerX < window.innerWidth / 2 ? "left" : "right";
      const distToEdge = nextSide === "left" ? dragPos.left : window.innerWidth - (dragPos.left + ORB_SIZE);
      const nextTucked = distToEdge <= 28;
      setSide(nextSide);
      setTop(dragPos.top);
      setTucked(nextTucked);
      setDragPos(null);
      persist(nextSide, dragPos.top, nextTucked);
      return;
    }

    setDragPos(null);
    if (tucked) {
      setTucked(false);
      persist(side, top, false);
    } else {
      onOpenDrawer();
    }
  };

  const style: React.CSSProperties = dragging && dragPos
    ? {
        position: "fixed",
        left: dragPos.left,
        top: dragPos.top,
        zIndex: 910,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: 5,
        touchAction: "none",
        userSelect: "none",
      }
    : {
        position: "fixed",
        top: Math.min(Math.max(64, top), typeof window !== "undefined" ? window.innerHeight - 80 : top),
        left: side === "left" ? (tucked ? -ORB_SIZE / 2 : 16) : "auto",
        right: side === "right" ? (tucked ? -ORB_SIZE / 2 : 16) : "auto",
        zIndex: 910,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: 5,
        opacity: tucked ? 0.48 : 1,
        transition: "left 0.28s cubic-bezier(0.22, 1, 0.36, 1), right 0.28s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.22s ease",
        touchAction: "none",
        userSelect: "none",
      };

  return (
    <div ref={wrapRef} style={style}>
      <button
        type="button"
        aria-label="智能助手悬浮球"
        title={tucked ? "点击展开完整悬浮球（支持拖动）" : "点击打开悬浮助手 · 拖到屏幕边缘可半隐贴边"}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerEnd}
        onPointerCancel={handlePointerEnd}
        style={{
          position: "relative",
          width: ORB_SIZE,
          height: ORB_SIZE,
          borderRadius: "50%",
          border: "2px solid rgba(255,255,255,0.85)",
          background: "linear-gradient(135deg, #2563eb 0%, #1d4ed8 100%)",
          color: "#fff",
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          cursor: dragging ? "grabbing" : "grab",
          boxShadow: "0 10px 26px rgba(29, 78, 216, 0.38)",
        }}
      >
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M12 2.5L14.5 9.5L21.5 12L14.5 14.5L12 21.5L9.5 14.5L2.5 12L9.5 9.5L12 2.5Z" fill="currentColor" />
        </svg>
        {badgeCount > 0 && (
          <span
            style={{
              position: "absolute",
              top: -4,
              right: -4,
              minWidth: 20,
              height: 20,
              padding: "0 5px",
              borderRadius: 99,
              background: "#dc2626",
              color: "#fff",
              fontSize: 11,
              fontWeight: 700,
              border: "2px solid #fff",
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            {badgeCount}
          </span>
        )}
      </button>
      {!tucked && !dragging && (
        <button
          type="button"
          onClick={() => {
            setTucked(true);
            persist(side, top, true);
          }}
          style={{
            border: "1px solid rgba(148,163,184,0.45)",
            background: "rgba(15,23,42,0.86)",
            color: "#e2e8f0",
            borderRadius: 99,
            padding: "2px 9px",
            fontSize: 11,
            cursor: "pointer",
            whiteSpace: "nowrap",
          }}
        >
          贴边
        </button>
      )}
    </div>
  );
};
