import React, { useEffect, useRef, useState } from "react";
import type { VisualActionPlan } from "../types/api";

interface GhostCursorOverlayProps {
  plan: VisualActionPlan | null;
  onDismiss: () => void;
}

/**
 * Independent non-blocking Ghost Cursor overlay inside agent_web.
 * pointer-events: none guarantees it NEVER blocks or hijacks the user's real OS mouse/keyboard.
 * Auto-pauses if the user clicks into any form field (human takeover), and ALWAYS stops before
 * final submit/confirm without auto-clicking.
 */
export const GhostCursorOverlay: React.FC<GhostCursorOverlayProps> = ({ plan, onDismiss }) => {
  const [visible, setVisible] = useState(false);
  const [pos, setPos] = useState({ x: -120, y: -120 });
  const [bubble, setBubble] = useState("");
  const [hudText, setHudText] = useState("");
  const [rippleKey, setRippleKey] = useState(0);
  const [paused, setPaused] = useState(false);
  const [speed, setSpeed] = useState<1 | 2>(1);
  const [awaitingConfirm, setAwaitingConfirm] = useState(false);
  const [replayNonce, setReplayNonce] = useState(0);

  const pausedRef = useRef(false);
  const speedRef = useRef<1 | 2>(1);
  const cancelRef = useRef(false);
  const hlRef = useRef<HTMLElement | null>(null);

  pausedRef.current = paused;
  speedRef.current = speed;

  const clearHighlight = () => {
    if (hlRef.current) {
      hlRef.current.classList.remove("web-agent-target-hl", "web-agent-confirm-hl");
      hlRef.current = null;
    }
  };

  useEffect(() => {
    if (!plan || plan.steps.length === 0) {
      clearHighlight();
      setVisible(false);
      return;
    }

    cancelRef.current = false;
    setPaused(false);
    setAwaitingConfirm(false);
    setVisible(true);
    setHudText(plan.title);

    const onHumanInput = (evt: PointerEvent) => {
      if (pausedRef.current || cancelRef.current) return;
      const target = evt.target as HTMLElement | null;
      if (!target) return;
      if (target.closest(".web-ghost-hud")) return;
      if (target.closest("input, select, textarea")) {
        setPaused(true);
        setHudText("检测到您正在手动输入，虚拟鼠标已礼貌让位（可随时继续或关闭）");
      }
    };
    window.addEventListener("pointerdown", onHumanInput, true);

    const sleep = (ms: number) =>
      new Promise<void>((resolve) => setTimeout(resolve, Math.max(25, ms / speedRef.current)));

    const waitIfPaused = async () => {
      while (pausedRef.current && !cancelRef.current) {
        await new Promise((r) => setTimeout(r, 80));
      }
    };

    const run = async () => {
      // Wait briefly for React to mount newly switched Dynamic Canvas elements
      await sleep(220);

      for (let i = 0; i < plan.steps.length; i += 1) {
        if (cancelRef.current) return;
        await waitIfPaused();
        const step = plan.steps[i];
        const tag = `[${i + 1}/${plan.steps.length}] ${step.label}`;
        setHudText(tag);

        let el: HTMLElement | null = null;
        if (step.webSelector) {
          el = document.querySelector(step.webSelector) as HTMLElement | null;
        }
        clearHighlight();
        if (el) {
          el.scrollIntoView({ behavior: "smooth", block: "center" });
          await sleep(200);
        }

        const rect = el
          ? el.getBoundingClientRect()
          : { left: window.innerWidth * 0.62, top: 220, width: 120, height: 32 };
        const cx = Math.min(window.innerWidth - 70, Math.max(40, rect.left + Math.min(rect.width * 0.45, 90)));
        const cy = Math.min(window.innerHeight - 70, Math.max(50, rect.top + rect.height * 0.5));
        setPos({ x: cx, y: cy });
        setBubble(tag);
        await sleep(380);
        setRippleKey((k) => k + 1);

        const isConfirm = step.action === "await_confirm" || step.riskLevel === "confirm_gate";
        if (el) {
          el.classList.add(isConfirm ? "web-agent-confirm-hl" : "web-agent-target-hl");
          hlRef.current = el;
        }

        if (isConfirm) {
          // Hard invariant: NEVER auto-click confirm/submit — stop and let human verify!
          setAwaitingConfirm(true);
          setHudText("已完成填表定位，停在确认/提交按钮旁等待人工核对（绝不自动提交）");
          return;
        }

        await sleep(460);
      }

      setHudText("可视化引导完成");
      await sleep(1600);
      if (!cancelRef.current) {
        clearHighlight();
        setVisible(false);
      }
    };

    void run();

    return () => {
      cancelRef.current = true;
      clearHighlight();
      window.removeEventListener("pointerdown", onHumanInput, true);
    };
  }, [plan, replayNonce]);

  if (!plan || !visible) return null;

  return (
    <>
      <div className="web-ghost-hud" role="status" aria-live="polite">
        <span
          style={{
            width: 8,
            height: 8,
            borderRadius: 99,
            background: awaitingConfirm ? "#fbbf24" : paused ? "#94a3b8" : "#38bdf8",
            flexShrink: 0,
          }}
        />
        <span style={{ maxWidth: 420, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {hudText}
        </span>
        <button type="button" onClick={() => setSpeed((s) => (s === 1 ? 2 : 1))}>
          {speed}x
        </button>
        {!awaitingConfirm && (
          <button type="button" onClick={() => setPaused((p) => !p)}>
            {paused ? "继续" : "暂停"}
          </button>
        )}
        <button type="button" onClick={() => setReplayNonce((n) => n + 1)}>
          重放
        </button>
        <button
          type="button"
          onClick={() => {
            cancelRef.current = true;
            clearHighlight();
            setVisible(false);
            onDismiss();
          }}
        >
          {awaitingConfirm ? "我来确认" : "接管/关闭"}
        </button>
      </div>

      <div className="web-ghost-layer" aria-hidden="true">
        <div
          className="web-ghost-cursor"
          style={{ transform: `translate3d(${Math.round(pos.x)}px, ${Math.round(pos.y)}px, 0)` }}
        >
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
            <path
              d="M4 2L20 11.2L12.6 13.4L9.2 21L4 2Z"
              fill={awaitingConfirm ? "#d97706" : "#1d4ed8"}
              stroke="#ffffff"
              strokeWidth="2"
              strokeLinejoin="round"
            />
          </svg>
          {bubble && <div className="web-ghost-bubble">{bubble}</div>}
        </div>
        {rippleKey > 0 && (
          <div
            key={rippleKey}
            className="web-ghost-ripple"
            style={{ left: Math.round(pos.x), top: Math.round(pos.y) }}
          />
        )}
      </div>
    </>
  );
};
