import { RefObject, useEffect, useId, useRef } from "react";

// The mouth, open by `o` (0 = closed, 1 = wide). Drawn in the portrait's 200 x 220 space, centred on x = 100.
function mouthPath(o: number) {
  const w = 9.5 - o * 1.8, top = 125 - o * 0.6, h = 1.5 + o * 10;
  return `M${100 - w} ${top} Q100 ${top - 1.2} ${100 + w} ${top} Q${100 + w - 1.5} ${top + h} 100 ${top + h} ` +
    `Q${100 - w + 1.5} ${top + h} ${100 - w} ${top} Z`;
}

const SKIN = "#c98f6b", SHADE = "#a8704f", HAIR = "#1f1714";

/**
 * The assistant as a person on camera: head and shoulders in front of a softly blurred room. The mouth follows the
 * AI's real voice (`level` is the RMS of its audio, measured by the meeting page in 20 ms slices), the eyes blink and
 * the head moves a little, so it reads as someone in the call rather than a bot icon.
 */
export function AiPerson({ level, speaking = false }: { level: RefObject<number>; speaking?: boolean }) {
  const uid = useId().replace(/[^\w-]/g, "");
  const mouth = useRef<SVGPathElement>(null);
  const clip = useRef<SVGPathElement>(null);
  const openMouth = useRef<SVGGElement>(null);
  const smile = useRef<SVGPathElement>(null);
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // Animate on the window it's drawn in: in the floating call box that's the box, which keeps drawing while the
    // meeting tab is in the background (a hidden tab gets no animation frames).
    const w = root.current?.ownerDocument.defaultView ?? window;
    let raf = 0, open = 0, drawn = -1;
    const tick = () => {
      const target = Math.min(1, Math.max(0, ((level.current ?? 0) - 0.012) / 0.11));
      open += (target - open) * (target > open ? 0.6 : 0.28);   // opens fast, closes a little slower, like speech
      if (Math.abs(open - drawn) > 0.015) {
        drawn = open;
        const d = mouthPath(open);
        mouth.current?.setAttribute("d", d);
        clip.current?.setAttribute("d", d);
        const talking = open > 0.06;
        openMouth.current?.setAttribute("opacity", talking ? "1" : "0");
        smile.current?.setAttribute("opacity", talking ? "0" : "1");
      }
      raf = w.requestAnimationFrame(tick);
    };
    raf = w.requestAnimationFrame(tick);
    return () => w.cancelAnimationFrame(raf);
  }, [level]);

  return (
    <div ref={root} className={`ai-cam ${speaking ? "is-speaking" : ""}`}>
      <svg className="ai-figure" viewBox="0 0 200 220" aria-hidden="true" focusable="false">
        <defs>
          <clipPath id={`${uid}-mouth`}><path ref={clip} d={mouthPath(0)} /></clipPath>
          <linearGradient id={`${uid}-top`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#3a5a80" /><stop offset="1" stopColor="#24395a" />
          </linearGradient>
        </defs>

        <g className="ai-body">
          <path d="M14 222 C16 182 44 163 76 157 C84 155 92 158 100 158 C108 158 116 155 124 157 C156 163 184 182 186 222 Z" fill={`url(#${uid}-top)`} />
          <path d="M84 155 L100 186 L116 155 Z" fill="#eef2f6" />
          <path d="M84 155 L100 186 L116 155" fill="none" stroke="#1d3150" strokeWidth="2.4" strokeLinejoin="round" />
          <path d="M88 122 L89 155 Q100 167 111 155 L112 122 Z" fill={SKIN} />
          <path d="M88 126 L112 126 L112 138 Q100 152 88 138 Z" fill={SHADE} opacity=".45" />
          <path d="M89 155 Q100 167 111 155" fill="none" stroke="#d8dfe8" strokeWidth="3" strokeLinecap="round" />
        </g>

        <g className="ai-head">
          <ellipse cx="63" cy="104" rx="6.5" ry="10" fill={SKIN} />
          <ellipse cx="137" cy="104" rx="6.5" ry="10" fill={SKIN} />
          <path d="M64.5 99 C61.5 102 61.5 107 64.5 110 M135.5 99 C138.5 102 138.5 107 135.5 110" fill="none" stroke={SHADE} strokeWidth="1.6" strokeLinecap="round" />
          <path d="M64 96 C64 62 80 44 100 44 C120 44 136 62 136 96 C136 126 120 148 100 148 C80 148 64 126 64 96 Z" fill={SKIN} />
          <path d="M66 104 C68 126 82 146 100 148 C88 142 76 128 72 104 Z" fill={SHADE} opacity=".35" />
          <path d="M70 114 C72 134 86 148 100 148 C114 148 128 134 130 114 C126 130 114 141 100 141 C86 141 74 130 70 114 Z" fill={HAIR} opacity=".1" />
          <circle cx="79" cy="115" r="6" fill="#e0806b" opacity=".16" />
          <circle cx="121" cy="115" r="6" fill="#e0806b" opacity=".16" />

          <path d="M61 98 C58 74 64 50 84 40 C98 33 118 33 130 41 C144 50 146 74 139 98 L136 98 C135 84 132 74 126 68 C116 72 100 70 92 63 C86 70 76 72 70 70 C66 78 64 88 64 98 Z" fill={HAIR} />
          <path d="M88 41 C100 37 114 38 124 44" fill="none" stroke="#fff" strokeOpacity=".09" strokeWidth="3" strokeLinecap="round" />

          <path d="M75 82 Q85 77 94 81 M106 81 Q115 77 125 82" fill="none" stroke={HAIR} strokeWidth="3.4" strokeLinecap="round" />
          <g className="ai-eyes">
            <g className="ai-look">
              <ellipse cx="85" cy="96" rx="4.2" ry="4.6" fill="#2b211d" />
              <ellipse cx="115" cy="96" rx="4.2" ry="4.6" fill="#2b211d" />
              <circle cx="86.4" cy="94.5" r="1.2" fill="#fff" opacity=".85" />
              <circle cx="116.4" cy="94.5" r="1.2" fill="#fff" opacity=".85" />
            </g>
          </g>
          <path d="M100 100 Q97.5 110 98.5 114 Q101 116 104 113.5" fill="none" stroke={SHADE} strokeWidth="2" strokeLinecap="round" />

          <path ref={smile} d="M91 126 Q100 132.5 109 126" fill="none" stroke="#7a3b2e" strokeWidth="2.4" strokeLinecap="round" />
          <g ref={openMouth} opacity="0">
            <path ref={mouth} d={mouthPath(0)} fill="#5b2522" />
            <g clipPath={`url(#${uid}-mouth)`}>
              <rect x="88" y="122" width="24" height="3.8" fill="#fafafa" />
              <ellipse cx="100" cy="137" rx="6" ry="4" fill="#c0605a" />
            </g>
          </g>

          <g fill="rgba(255,255,255,.06)" stroke="#262b33" strokeWidth="2.2">
            <rect x="72" y="86" width="25" height="19" rx="7" />
            <rect x="103" y="86" width="25" height="19" rx="7" />
          </g>
          <path d="M97 93 Q100 91 103 93 M72 92 L64 90 M128 92 L136 90" fill="none" stroke="#262b33" strokeWidth="2.2" strokeLinecap="round" />
          <path d="M76 101 L82 90 M107 101 L113 90" stroke="#fff" strokeOpacity=".18" strokeWidth="1.4" strokeLinecap="round" />
        </g>
      </svg>
    </div>
  );
}
