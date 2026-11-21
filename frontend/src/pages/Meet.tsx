import { CSSProperties, FormEvent, ReactNode, useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { IAgoraRTCRemoteUser, IRemoteAudioTrack, IRemoteVideoTrack } from "agora-rtc-sdk-ng";
import { api, authToken, Line, Pack, withKey } from "../lib/api";
import { AI_SILENT_MS, Call, joinCall, leaveCall, startScreen, stopScreen } from "../lib/agora";
import { startFrameCapture } from "../lib/frames";
import { useSession } from "../lib/useSession";
import { useCamera } from "../lib/useCamera";
import { every } from "../lib/ticker";
import { Highlight, Steps } from "../components/Panels";
import { Markdown, downloadText } from "../components/Markdown";
import { FloatingHelper, useFloatingWindow } from "../components/FloatingHelper";
import { LangPicker } from "../components/LangPicker";
import { AgentGraph } from "../components/AgentGraph";
import { Icon, IconName } from "../components/meet/Icon";
import { AiPerson } from "../components/meet/AiPerson";
import { CopyCard } from "../components/FloatingHelper";
import { MaskedPeek } from "../components/MaskedPeek";
import { current as copyNow, fromLine } from "../lib/copyable";
import "../meet.css";

type Panel = "info" | "people" | "chat" | "steps";
type Menu = "more" | "react" | "mic" | "cam";

const PANELS: { id: Panel; icon: IconName; label: string }[] = [
  { id: "info", icon: "info", label: "Meeting details" },
  { id: "people", icon: "people", label: "People" },
  { id: "chat", icon: "chat", label: "In-call messages" },
  { id: "steps", icon: "steps", label: "Steps" },
];
const REACTIONS = ["💖", "👍", "🎉", "👏", "😂", "😮", "😢", "🤔", "👎"];
const MODE_NOTE: Record<string, string> = {
  investigating: "Looking into it…", waiting_expert: "Checking with the team…", handoff: "Bringing in a specialist…",
};
const AVATAR_COLORS = ["#1e8e3e", "#e8710a", "#9334e6", "#d01884", "#1a73e8", "#12a4af", "#c5221f", "#795548"];
const colorFor = (s: string) => AVATAR_COLORS[[...s].reduce((a, c) => a + c.charCodeAt(0), 0) % AVATAR_COLORS.length];
const initialOf = (s: string) => (s.trim()[0] || "?").toUpperCase();
const KEY = /Mac|iPhone|iPad/.test(navigator.userAgent) ? "⌘" : "Ctrl";
const clock = (d: Date) => d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

export default function Meet() {
  const { sid = "" } = useParams();
  const { session, guide, pointerConnected, runs, audio, expecting, masked } = useSession(sid);
  const call = useRef<Call | null>(null);
  const stopFrames = useRef<(() => void) | null>(null);
  const [joined, setJoined] = useState(false);
  const [joining, setJoining] = useState(false);
  const [left, setLeft] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [aiSpeaking, setAiSpeaking] = useState(false);
  const [meSpeaking, setMeSpeaking] = useState(false);
  const [humanIn, setHumanIn] = useState(false);
  const [face, setFace] = useState<IRemoteVideoTrack | null>(null);   // the AI's face (Protoface avatar), when on
  // The lobby's switch for that face (credits are limited, so rehearsals can switch it off). Remembered per browser.
  const [faceInfo, setFaceInfo] = useState<{ available: boolean; can_start?: boolean; minutes?: number; plan?: string } | null>(null);
  const [faceWanted, setFaceWanted] = useState(() => { try { return localStorage.getItem("ia.face") !== "off"; } catch { return true; } });
  useEffect(() => { api<typeof faceInfo>("/api/face").then(setFaceInfo).catch(() => setFaceInfo(null)); }, []);
  const pickFace = (on: boolean) => { setFaceWanted(on); try { localStorage.setItem("ia.face", on ? "on" : "off"); } catch { /* private window */ } };
  const [humanSpeaking, setHumanSpeaking] = useState(false);
  const [muted, setMuted] = useState(false);
  const [micGen, setMicGen] = useState(0);        // bumped when the mic device changes, so the voice detector re-attaches
  const [aiFailed, setAiFailed] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [typed, setTyped] = useState("");
  const [showReport, setShowReport] = useState(true);
  const [panel, setPanel] = useState<Panel | null>(() => (window.innerWidth >= 1100 ? "steps" : null));
  const [menu, setMenu] = useState<Menu | null>(null);
  const [captions, setCaptions] = useState(true);
  const [captionAt, setCaptionAt] = useState(0);
  const [hand, setHand] = useState(false);
  const [floats, setFloats] = useState<{ id: number; emoji: string; x: number }[]>([]);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [pack, setPack] = useState<Pack | null>(null);
  const [seenHighlight, setSeenHighlight] = useState(0);
  const [now, setNow] = useState(() => new Date());
  const aiLevel = useRef(0);                      // the AI's voice level right now (drives its mouth)
  const screenEl = useRef<HTMLDivElement>(null);
  const camWanted = useRef(true);
  const cam = useCamera();
  const floating = useFloatingWindow();
  const [extensionVersion, setExtensionVersion] = useState<string | null>(null);
  useEffect(() => {
    // Tell our pointer extension which meeting this is (works without a page reload), and hear back from it.
    const onMsg = (e: MessageEvent) => {
      if (e.source === window && e.data?.source === "implementai-extension" && e.data.type === "paired" && e.data.sid === sid)
        setExtensionVersion(e.data.version || "?");
    };
    window.addEventListener("message", onMsg);
    const announce = () => window.postMessage({ source: "implementai-page", type: "pair", sid }, location.origin);
    announce();
    const t = window.setInterval(announce, 3000);
    return () => { window.removeEventListener("message", onMsg); window.clearInterval(t); };
  }, [sid]);

  useEffect(() => () => { stopFrames.current?.(); leaveCall(call.current); }, []);

  // The call comes along when they go to the product's tab: Chrome opens the floating call box by itself when a page
  // in a call (mic on) is switched away from. They can also open it with the Pop out button.
  useEffect(() => {
    if (!joined || !floating.supported) return;
    const ms = navigator.mediaSession as any;
    try { ms?.setActionHandler("enterpictureinpicture", () => { void floating.open().catch(() => {}); }); } catch { /* older Chrome */ }
    return () => { try { ms?.setActionHandler("enterpictureinpicture", null); } catch { /* older Chrome */ } };
  }, [joined]);

  // Like Meet's green room: the camera preview starts on arrival (it never leaves this device).
  useEffect(() => { void cam.start(); }, []);

  useEffect(() => {
    if (session?.pack_id) api<Pack>(`/api/packs/${session.pack_id}`).then(setPack).catch(() => {});
  }, [session?.pack_id]);

  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 10_000);
    return () => window.clearInterval(id);
  }, []);

  // A Murf voice sample the AI wants everyone to hear: play it here, with the mic off meanwhile so the AI (and the
  // customer's bot) don't hear it as the customer talking.
  const [playing, setPlaying] = useState<string>("");
  useEffect(() => {
    if (!audio || !joined) return;
    const el = new Audio(withKey(audio.url));
    const mic = call.current?.mic;
    const wasOn = !muted;
    const restore = () => { setPlaying(""); if (wasOn) mic?.setEnabled(true).catch(() => {}); };
    setPlaying(audio.label);
    if (wasOn) mic?.setEnabled(false).catch(() => {});
    el.onended = restore;
    el.onerror = restore;
    el.play().catch(restore);
    return () => { el.pause(); restore(); };
  }, [audio?.ts]);

  // Instant reactions: short Murf clips in the AI's own voice ("Yes, that's it!"), made when the AI joins and played
  // right here ~0.1 s after the customer does something (the next instruction follows through Agora). The mic is
  // muted (not stopped) while one plays, so the AI never hears its own clip as the customer talking.
  // Also whole lines prepared in advance ("Correct! Now click Models."), so a reaction is heard in ~0.1 s, not ~1 s.
  // A newer clip replaces one still playing; the customer starting to talk stops it (see the voice detector below).
  const clipStop = useRef<(() => void) | null>(null);
  useEffect(() => {
    const cache = new Map<string, HTMLAudioElement>();
    const load = (url: string) => {
      let el = cache.get(url);
      if (!el) { el = new Audio(withKey(url)); el.preload = "auto"; el.load(); cache.set(url, el); }
      return el;
    };
    const onClips = (e: Event) => Object.values((e as CustomEvent).detail || {}).forEach((u) => load(String(u)));
    const onClip = (e: Event) => {
      const d = (e as CustomEvent).detail || {};
      if (!d.url) return;
      clipStop.current?.();
      const el = load(d.url);
      const mic = call.current?.mic;
      const wasMuted = !!mic?.muted;
      if (!wasMuted) mic?.setMuted(true).catch(() => {});
      let over = false;
      const done = () => {
        if (over) return;
        over = true;
        if (clipStop.current === stop) clipStop.current = null;
        if (!wasMuted) mic?.setMuted(false).catch(() => {});
      };
      const stop = () => { el.pause(); done(); };
      clipStop.current = stop;
      el.currentTime = 0;
      el.onended = done;
      el.onerror = done;
      el.play().catch(done);
    };
    window.addEventListener("ai-clips", onClips);
    window.addEventListener("ai-clip", onClip);
    return () => { window.removeEventListener("ai-clips", onClips); window.removeEventListener("ai-clip", onClip); };
  }, []);

  // Who is talking: the AI from Agora's audio level of its voice, the customer from their mic measured here in 20 ms
  // slices. The server uses it so the AI never talks over anyone, to notice speech that recognition missed, and to
  // carry on after a noise cut the AI off.
  // Barge-in: ~200 ms after the customer starts talking over the AI, its voice is turned down here. Agora's own stop
  // takes ~0.8-1.2 s (measured), so without this the customer would hear the AI talk over them meanwhile.
  // Speech vs noise (measured on a call, 20 ms slices): a voice is ~0.1 and above 0.06 in 60-70% of slices; a TV in the
  // room + typing + a fan were 0.02-0.05 and above 0.06 in 0-37%. So the customer counts as talking only when most of
  // the last 8 slices are well above the room's noise level (2.5x), which keeps adapting, and about as loud as their own
  // voice (a TV after the browser's gain control was 0.42x the customer's voice; the customer cutting in was 0.72x).
  useEffect(() => {
    if (!joined) return;
    type Sp = { talking: boolean; start: number; lastLoud: number; loudSince: number };
    const ai: Sp = { talking: false, start: 0, lastLoud: 0, loudSince: 0 };
    const me: Sp = { talking: false, start: 0, lastLoud: 0, loudSince: 0 };
    let ducked = 0;     // when the AI was turned down for the customer (0 = normal volume)
    // Agora no longer stops the AI on any sound (a fan, a TV, typing cut nearly every line in call 295c52ef): when the
    // customer's voice keeps going over the AI for half a second, this page asks the server to stop it.
    const BARGE_MS = 500;
    let bargeAsked = false;
    // Hush: the customer just did what the AI was explaining (the server saw it on screen), so the AI stops mid-sentence
    // like a person would. Muted here at once; Agora's interrupt stops the line itself a little later. The voice comes
    // back once the old line has really stopped (no AI sound for 120 ms, measured on its audio in 20 ms slices, after
    // the server sent the next line), so the next line ("Oh, you're already there…") is heard in full and nothing of
    // the old one leaks through. Agora's own volume meter lags ~300 ms, too slow for this.
    let hushed = 0, hushStopped = 0, aiSoundAt = 0;
    let aiAn: AnalyserNode | null = null, aiTrackId = "";
    const aiBuf = new Float32Array(1024);
    const onHush = (e: Event) => {
      const phase = (e as CustomEvent).detail?.phase;
      if (phase === "now") { hushed = Date.now(); hushStopped = 0; volume(0); }
      else if (phase === "stopped" && hushed) hushStopped = Date.now();
    };
    window.addEventListener("ai-hush", onHush);
    let voice = 0;      // how loud this customer's own voice is (learned while they talk and the AI is quiet)
    const slices: number[] = [];                     // mic level of the last 1.5 s, in 20 ms slices
    const send = (who: string, talking: boolean, ms = 0, extra: Record<string, unknown> = {}) =>
      fetch(`/api/sessions/${sid}/talk`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ who, talking, ms: Math.round(ms), ...extra }) }).catch(() => {});
    const volume = (v: number) => { try { agentAudio.current?.setVolume(v); } catch {} };
    const step = (sp: Sp, loud: boolean, minMs: number, now: number): "start" | "stop" | null => {
      if (loud) {
        if (!sp.loudSince) sp.loudSince = now;
        sp.lastLoud = now;
        if (!sp.talking && now - sp.loudSince >= minMs) { sp.talking = true; sp.start = sp.loudSince; return "start"; }
      } else {
        sp.loudSince = 0;
        if (sp.talking && now - sp.lastLoud > 700) { sp.talking = false; return "stop"; }
      }
      return null;
    };
    let ctx: AudioContext | null = null, an: AnalyserNode | null = null;
    const buf = new Float32Array(1024);              // ~21 ms at 48 kHz
    let micCopy: MediaStreamTrack | null = null;
    try {
      // A copy of the mic: it keeps hearing the customer while an instant clip mutes what Agora gets (barge-in).
      const track = call.current?.mic?.getMediaStreamTrack();
      if (track) {
        micCopy = track.clone();
        ctx = new AudioContext();
        an = ctx.createAnalyser(); an.fftSize = buf.length;
        ctx.createMediaStreamSource(new MediaStream([micCopy])).connect(an);
        void ctx.resume();
      }
    } catch { an = null; }
    const micSlice = () => {
      if (!an || muted) return 0;
      an.getFloatTimeDomainData(buf);
      let sum = 0;
      for (const v of buf) sum += v * v;
      return Math.sqrt(sum / buf.length);
    };
    const stopTicks = every(20, () => {     // (a worker keeps time: not slowed in a background tab)
      const now = Date.now();
      let aiLevelNow = 0;
      try { aiLevelNow = agentAudio.current?.getVolumeLevel() ?? 0; } catch {}
      // The AI's voice (Agora measures it before the playback volume, so turning it down doesn't hide it).
      const a = step(ai, aiLevelNow > 0.03, 150, now);
      let mouth = 0;
      try {                                          // the AI's audio itself, 20 ms slices (for the hush)
        const tr = agentAudio.current?.getMediaStreamTrack();
        if (ctx && tr && tr.id !== aiTrackId) {
          aiTrackId = tr.id;
          aiAn = ctx.createAnalyser(); aiAn.fftSize = aiBuf.length;
          ctx.createMediaStreamSource(new MediaStream([tr])).connect(aiAn);
        }
        if (aiAn) {
          aiAn.getFloatTimeDomainData(aiBuf);
          let sum = 0;
          for (const v of aiBuf) sum += v * v;
          mouth = Math.sqrt(sum / aiBuf.length);
          if (mouth > 0.01) aiSoundAt = now;
        }
      } catch { aiAn = null; }
      // Its face on screen moves with what the customer actually hears: still while hushed, barely while turned down.
      aiLevel.current = hushed ? 0 : ducked ? mouth * 0.15 : mouth;
      if (hushed) {
        const silentFor = now - (aiAn ? aiSoundAt : ai.lastLoud);
        if ((hushStopped && silentFor > 120) || now - hushed > 2500) {
          hushed = 0; hushStopped = 0; volume(ducked ? 10 : 100);
        }
      }
      if (a === "start") { send("ai", true); setAiSpeaking(true); }
      if (a === "stop") {
        send("ai", false, ai.lastLoud - ai.start, { quiet_ms: now - ai.lastLoud });
        setAiSpeaking(false);
        if (ducked) { if (!hushed) volume(100); ducked = 0; }
      }
      // The customer. Room noise and the AI's echo = the quieter 30% of the last 1.5 s (speech always has gaps between
      // words, so this keeps adapting even while someone talks). Nothing counts in the first 300 ms of an AI line,
      // while its echo starts.
      slices.push(micSlice());
      if (slices.length > 75) slices.shift();
      const floor = [...slices].sort((x, y) => x - y)[Math.floor(slices.length * 0.3)] ?? 0;
      const need = Math.max(0.05, floor * 2.5);
      const learning = ai.talking && now - ai.start < 300;
      const last8 = slices.slice(-8);
      const typical = [...last8].sort((x, y) => x - y)[4] ?? 0;
      // A TV or a colleague is speech too: it counts only if about as loud as this customer's own voice.
      const aiOn = ai.talking || now - ai.lastLoud < 400;
      const voiced = !learning && last8.filter((v) => v > need).length >= 5 && (!voice || typical >= 0.5 * voice);
      if (voiced && me.talking && !aiOn) voice = voice ? voice * 0.98 + typical * 0.02 : typical;
      const c = step(me, voiced, 0, now);
      if (c === "start") {
        const barge = ai.talking || !!clipStop.current;
        clipStop.current?.();                          // they talk over a clip: it stops, and Agora hears them again
        send("customer", true, 0, { barge });
        setMeSpeaking(true);
        if (barge && !ducked) { if (!hushed) volume(10); ducked = now; }
      }
      if (c === "stop") { send("customer", false, me.lastLoud - me.start); setMeSpeaking(false); bargeAsked = false; }
      if (ducked && me.talking && aiOn && !bargeAsked && me.lastLoud - me.start >= BARGE_MS) {
        bargeAsked = true;
        send("customer", true, me.lastLoud - me.start, { barge: true, interrupt: true });
      }
      // Stay turned down while the customer talks (Agora's stop took 0.5-2.6 s with its speaker lock). If they've gone
      // quiet and the AI is still talking, Agora decided it wasn't the customer's voice (a cough, a knock): bring the
      // AI back up. Never longer than 3 s: by then Agora has stopped the AI if it's going to.
      if (ducked && ai.talking && now - ai.lastLoud < 150 &&
          ((!me.talking && now - ducked > 800) || now - ducked > 3000)) {
        if (!hushed) volume(100);
        ducked = 0;
      }
    });
    return () => {
      stopTicks(); window.removeEventListener("ai-hush", onHush); volume(100); void ctx?.close();
      try { micCopy?.stop(); } catch { /* already gone */ }
      aiLevel.current = 0; setMeSpeaking(false);
    };
  }, [joined, muted, sid, micGen]);

  const agentAudio = useRef<IAgoraRTCRemoteUser["audioTrack"] | null>(null);   // the AI as the customer hears it
  const voiceAudio = useRef<IRemoteAudioTrack | null>(null);
  const faceAudio = useRef<IRemoteAudioTrack | null>(null);
  const faceGone = useRef(false);
  const humanAudio = useRef<IAgoraRTCRemoteUser["audioTrack"] | null>(null);
  const onUser = (u: IAgoraRTCRemoteUser, kind: string, on: boolean) => {
    if (!call.current) return;
    const info = call.current.info;
    // With a face in the call, the face speaks (lib/agora.ts plays it instead of the plain voice): turning the AI
    // down when the customer talks, its speaking ring and its mouth all follow whichever one is audible.
    if (kind === "audio" && (u.uid === info.agent_uid || u.uid === info.avatar_uid)) {
      if (u.uid === info.avatar_uid) faceAudio.current = on ? u.audioTrack || null : null;
      else voiceAudio.current = on ? u.audioTrack || null : null;
      agentAudio.current = faceAudio.current || voiceAudio.current;
    }
    if (kind === "video" && u.uid === info.avatar_uid) setFace(on ? u.videoTrack || null : null);
    // The face left but the AI is still in the call (Protoface ended its session: Free plan = 2 minutes). If no plain
    // voice is coming through either, the AI re-joins voice-only and carries on (POST face/ended).
    if (!on && u.uid === info.avatar_uid && !faceGone.current) {
      faceGone.current = true;                     // audio, video and "left" each say so: ask once
      window.setTimeout(() => {
        if (call.current && !faceAudio.current && !voiceAudio.current) {
          void api(`/api/sessions/${sid}/face/ended`, { method: "POST" }).catch(() => {});
        }
      }, 1500);
    }
    if (on && u.uid === info.avatar_uid) faceGone.current = false;
    if (u.uid === call.current.info.human_uid && kind === "audio") {
      humanAudio.current = on ? u.audioTrack || null : null;
      setHumanIn(on);
    }
  };

  // The specialist's speaking ring (their Agora audio level, 5x a second is plenty for a border).
  useEffect(() => {
    if (!humanIn) { setHumanSpeaking(false); return; }
    setHand(false);
    const id = window.setInterval(() => {
      let l = 0;
      try { l = humanAudio.current?.getVolumeLevel() ?? 0; } catch {}
      setHumanSpeaking(l > 0.05);
    }, 200);
    return () => window.clearInterval(id);
  }, [humanIn]);

  // Your presentation, shown back to you like Meet does.
  useEffect(() => {
    const t = call.current?.screen;
    if (sharing && t && screenEl.current) t.play(screenEl.current, { fit: "contain" });
  }, [sharing]);

  // Captions: the latest line, for 9 s after it arrives.
  const lines = session?.transcript ?? [];
  useEffect(() => { if (joined && lines.length) setCaptionAt(Date.now()); }, [lines.length]);
  useEffect(() => {
    if (!captionAt) return;
    const t = window.setTimeout(() => setCaptionAt(0), 9000);
    return () => window.clearTimeout(t);
  }, [captionAt]);

  useEffect(() => {
    if (!info) return;
    const t = window.setTimeout(() => setInfo(""), 6000);
    return () => window.clearTimeout(t);
  }, [info]);

  const hl = session?.highlight;
  useEffect(() => { if (panel === "steps" && hl) setSeenHighlight(hl.ts); }, [panel, hl?.ts]);

  const topic = guide?.title || "Help session";
  useEffect(() => { document.title = `${topic} · ImplementAI`; }, [topic]);

  // Meet's shortcuts: ⌘/Ctrl + D microphone, ⌘/Ctrl + E camera, Esc closes a menu.
  const keys = useRef({ mic: () => {}, cam: () => {} });
  keys.current = { mic: () => void toggleMute(), cam: toggleCam };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { setMenu(null); return; }
      if (!(e.metaKey || e.ctrlKey) || e.shiftKey || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k === "d") { e.preventDefault(); keys.current.mic(); }
      else if (k === "e") { e.preventDefault(); keys.current.cam(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  async function join() {
    setError("");
    setAiFailed(false);
    setJoining(true);
    try {
      const withFace = !!faceInfo?.available && faceWanted;
      // The face takes longer to start than the plain voice, so it gets more time before the AI counts as silent.
      call.current = await joinCall(sid, "customer", onUser, { onAiSilent: aiSilent, aiSilentMs: withFace ? 12000 : AI_SILENT_MS });
      if (muted) await call.current.mic?.setEnabled(false).catch(() => {});
      setJoined(true);
      setLeft(false);
      if (camWanted.current && !cam.on && !cam.starting) void cam.start();
      await api(`/api/sessions/${sid}/agent/start?face=${withFace}`, { method: "POST" }).catch((e) => {
        setAiFailed(true);
        setError(`The assistant could not join: ${e.message}`);
      });
    } catch (e: any) {
      setError(e.message || String(e));
    } finally {
      setJoining(false);
    }
  }

  // The AI joined but no sound came from it (lib/agora.ts): the server swaps in a new one with the same first words.
  function aiSilent() {
    api<{ agent_id?: string; skipped?: string }>(`/api/sessions/${sid}/agent/silent`, { method: "POST" })
      .then((r) => {
        if (r.agent_id) setInfo("Connecting the assistant's voice…");
        else if (r.skipped === "gave up") setError("The assistant's voice isn't coming through. Leave and join again.");
      })
      .catch(() => {});
  }

  async function share() {
    if (!call.current) return;
    try {
      const track = await startScreen(call.current, () => unshare());
      stopFrames.current = startFrameCapture(track.getMediaStreamTrack(), sid);
      setSharing(true);
      void floating.open().catch(() => {});      // needs the click still fresh: if the picker took too long, it opens on tab switch
      await api(`/api/sessions/${sid}/screen`, { method: "POST", json: { shared: true } });
    } catch (e: any) {
      if (!String(e?.message).includes("Permission denied")) setError(`Screen share failed: ${e.message}`);
    }
  }

  async function unshare() {
    stopFrames.current?.();
    stopFrames.current = null;
    if (call.current) await stopScreen(call.current);
    setSharing(false);
    await api(`/api/sessions/${sid}/screen`, { method: "POST", json: { shared: false } });
  }

  async function toggleMute() {
    const mic = call.current?.mic;
    if (!mic) { setMuted((m) => !m); return; }      // in the green room: join muted or not
    await mic.setEnabled(muted);
    setMuted(!muted);
  }

  function toggleCam() {
    camWanted.current = !(cam.on || cam.starting);
    cam.toggle();
  }

  async function leave() {
    setMenu(null);
    stopFrames.current?.();
    stopFrames.current = null;
    if (sharing) await api(`/api/sessions/${sid}/screen`, { method: "POST", json: { shared: false } }).catch(() => {});
    await api(`/api/sessions/${sid}/agent/stop`, { method: "POST" }).catch(() => {});
    await leaveCall(call.current);
    call.current = null;
    agentAudio.current = null;
    humanAudio.current = null;
    setJoined(false);
    setSharing(false);
    setLeft(true);
    setHand(false);
    floating.close();
    setAiSpeaking(false);
    setHumanIn(false);
    setFace(null);
    camWanted.current = cam.on;
    cam.stop();
  }

  async function sendTyped(e: FormEvent) {
    e.preventDefault();
    if (!typed.trim()) return;
    const t = typed;
    setTyped("");
    await api(`/api/sessions/${sid}/chat`, { method: "POST", json: { text: t } }).catch((err) => setError(err.message));
  }

  async function raiseHand() {
    setMenu(null);
    if (hand) { setInfo("A specialist has already been asked to join."); return; }
    setHand(true);
    try {
      await api(`/api/sessions/${sid}/call-human`, { method: "POST" });
      setInfo("Hand raised: a specialist is being asked to join.");
    } catch (e: any) {
      setHand(false);
      setError(e.message);
    }
  }

  function testHighlight() {
    setMenu(null);
    api(`/api/sessions/${sid}/point`, { method: "POST", json: {} }).then((r) => setInfo(r.pointer_connected
      ? `Highlight sent to "${r.target}". Switch to the product tab to see it.`
      : `Highlight sent to "${r.target}", but the extension is not connected to this meeting. Reload the extension and this page.`))
      .catch((e) => setError(e.message));
  }

  function react(emoji: string) {
    const id = Date.now() + Math.random();
    setFloats((f) => [...f.slice(-12), { id, emoji, x: Math.round(Math.random() * 64) }]);
    window.setTimeout(() => setFloats((f) => f.filter((x) => x.id !== id)), 3200);
  }

  async function openDevices(kind: "mic" | "cam") {
    if (menu === kind) { setMenu(null); return; }
    setMenu(kind);
    try { setDevices(await navigator.mediaDevices.enumerateDevices()); } catch { setDevices([]); }
  }

  async function pickMic(id: string) {
    setMenu(null);
    try {
      await call.current?.mic?.setDevice(id);
      setMicGen((g) => g + 1);
    } catch (e: any) {
      setError(`Could not switch microphone: ${e.message}`);
    }
  }

  function pickCam(id: string) {
    setMenu(null);
    camWanted.current = true;
    void cam.start(id);
  }

  function copyLink() {
    navigator.clipboard?.writeText(location.href).then(() => setInfo("Meeting link copied")).catch(() => setError("Could not copy the link"));
  }

  if (!session) return <div className="gm-loading"><span className="gm-spinner" /> Loading meeting…</div>;

  const assistant = pack?.name ? `${pack.name} Assistant` : "Assistant";
  const specialist = pack?.human?.name || "Specialist";
  const me = session.customer_name || "You";
  const aiHere = !!session.agent_id;
  const bot = session.listening?.what === "bot" ? session.listening.name : "";
  const who = (role: string) => role === "ai" ? assistant : role === "customer" ? me : role === "expert" ? specialist
    : role.charAt(0).toUpperCase() + role.slice(1);

  const reportModal = session.report && showReport && (
    <div className="gm-modal" role="dialog" aria-modal="true" aria-label="Session report">
      <div className="gm-modal-card">
        <Markdown text={session.report} />
        {runs.find((r) => r.graph === "reflect") && <AgentGraph run={runs.find((r) => r.graph === "reflect")!} />}
        <div className="gm-modal-actions">
          <button className="gm-text-btn" onClick={() => window.print()}>Print / PDF</button>
          <button className="gm-text-btn" onClick={() => setShowReport(false)}>Close</button>
          <button className="gm-join" onClick={() => downloadText(`report-${sid}.md`, session.report!)}>Download report</button>
        </div>
      </div>
    </div>
  );

  // ---------- Green room ----------
  if (!joined && !left) {
    return (
      <>
        <div className="gm-lobby">
          <header className="gm-lobby-top">
            <Logo />
            <div className="gm-lobby-me"><span>{me}</span><Avatar name={me} size="sm" /></div>
          </header>
          <main className="gm-lobby-main">
            <div className="gm-preview">
              {cam.stream ? <SelfVideo stream={cam.stream} />
                : <div className="gm-preview-off">{cam.starting ? "Camera is starting" : cam.error || "Camera is off"}</div>}
              <div className="gm-preview-name">{me}</div>
              <div className="gm-preview-ctrls">
                <button className={`gm-round ${muted ? "is-off" : ""}`} onClick={toggleMute}
                        aria-label={muted ? "Turn on microphone" : "Turn off microphone"} data-tip={muted ? "Turn on microphone" : "Turn off microphone"}>
                  <Icon name={muted ? "micOff" : "mic"} />
                </button>
                <button className={`gm-round ${cam.on || cam.starting ? "" : "is-off"}`} onClick={toggleCam}
                        aria-label={cam.on ? "Turn off camera" : "Turn on camera"} data-tip={cam.on ? "Turn off camera" : "Turn on camera"}>
                  <Icon name={cam.on || cam.starting ? "cam" : "camOff"} />
                </button>
              </div>
            </div>
            <div className="gm-ready">
              <h1>Ready to join?</h1>
              <p className="gm-ready-topic">{topic}</p>
              <div className="gm-ready-who">
                <span className="gm-mini-ai"><AiPerson level={aiLevel} /></span>
                <span>{assistant} will meet you in the call</span>
              </div>
              {faceInfo?.available && (
                <label className="gm-face-switch">
                  <input type="checkbox" checked={faceWanted} onChange={(e) => pickFace(e.target.checked)} />
                  <span>
                    Show {assistant}'s face
                    <small>{faceInfo.can_start
                      ? `A realistic face speaks the AI's words · ${faceInfo.minutes} min of face time left${faceInfo.plan === "free" ? " (2 min per call on the free plan)" : ""}`
                      : "No face time left right now: voice only"}</small>
                  </span>
                </label>
              )}
              {session.returning && (
                <p className="gm-ready-back">Welcome back! The assistant remembers your last call ({session.returning.last_topic}).</p>
              )}
              <button className="gm-join" onClick={join} disabled={joining}>
                {joining ? <><span className="gm-spinner light" /> Joining…</> : "Join now"}
              </button>
              <p className="gm-fine">The assistant guides you by voice and tells you exactly where to click. You stay in
                control: it never clicks for you. Your browser will ask to use your microphone.</p>
              {error && <p className="gm-lobby-error" role="alert">{error}</p>}
            </div>
          </main>
        </div>
        {reportModal}
      </>
    );
  }

  // ---------- After leaving ----------
  if (left && !joined) {
    return (
      <>
        <div className="gm-lobby gm-left">
          <header className="gm-lobby-top"><Logo /></header>
          <main className="gm-left-main">
            <h1>You left the meeting</h1>
            <div className="gm-left-actions">
              <button className="gm-outline" onClick={join} disabled={joining}>{joining ? "Rejoining…" : "Rejoin"}</button>
              {session.report && <button className="gm-join" onClick={() => setShowReport(true)}>View report</button>}
              {authToken() && <button className="gm-outline" onClick={() => { location.href = "/onboarding"; }}>Back to onboarding</button>}
            </div>
            {error && <p className="gm-lobby-error" role="alert">{error}</p>}
          </main>
        </div>
        {reportModal}
      </>
    );
  }

  // ---------- In the call ----------
  const aiTile = (
    <Tile key="ai" name={assistant} tag speaking={aiSpeaking && aiHere}>
      {face ? <FaceVideo track={face} /> : <AiPerson level={aiLevel} speaking={aiSpeaking} />}
      {!aiHere && <div className="gm-tile-status">{aiFailed ? "Not in the call" : <><span className="gm-spinner light" /> Joining…</>}</div>}
    </Tile>
  );
  const others = [
    aiTile,
    humanIn && <Tile key="human" name={specialist} speaking={humanSpeaking}><Avatar name={specialist} /></Tile>,
    bot && <Tile key="bot" name={bot}><Avatar name={bot} /></Tile>,
  ].filter(Boolean);
  const selfTile = (
    <Tile key="me" name="You" muted={muted} speaking={meSpeaking && !muted} className="is-self">
      {cam.stream ? <SelfVideo stream={cam.stream} /> : <Avatar name={me} />}
      {hand && <span className="gm-tile-hand" title="Hand raised"><Icon name="hand" size={16} /></span>}
    </Tile>
  );
  const layout = sharing ? "present" : others.length === 1 ? "solo" : "grid";

  const lastAi = [...lines].reverse().find((l) => l.role === "ai");
  const copy = copyNow(expecting, lastAi?.text);
  const notices: ReactNode[] = [];
  if (!sharing) notices.push(
    <Notice key="share" icon="present" action={{ label: "Present now", onClick: share }}>
      Present your screen so the assistant can see where you are
    </Notice>);
  if (MODE_NOTE[session.mode]) notices.push(<Notice key="mode" busy>{MODE_NOTE[session.mode]}</Notice>);
  if (bot) notices.push(
    <Notice key="bot" icon="people">{bot} is in the call. Say something to it in Hindi
      <span className="gm-dim"> (the assistant is listening quietly; say “theek hai” when you're done)</span></Notice>);
  if (copy && !floating.win) notices.push(<CopyCard key={`copy-${copy.text}`} copy={copy} />);
  if (playing) notices.push(<Notice key="play" icon="sparkle">{playing}</Notice>);
  if (hl && hl.ts !== seenHighlight && panel !== "steps") notices.push(
    <Notice key="hl" icon="target" action={{ label: "Show", onClick: () => setPanel("steps") }}>
      Look here: <b>{hl.target}</b></Notice>);
  if (session.mode === "done" && session.report && !showReport) notices.push(
    <Notice key="done" icon="check" action={{ label: "View report", onClick: () => setShowReport(true) }}>All done</Notice>);

  const last: Line | undefined = lines[lines.length - 1];
  const people = 2 + (humanIn ? 1 : 0) + (bot ? 1 : 0);
  let micId: string | undefined;
  try { micId = call.current?.mic?.getMediaStreamTrack().getSettings().deviceId; } catch { micId = undefined; }
  const stepsTotal = guide?.steps.length || 0;
  const stepsDone = Math.min(session.step_index, stepsTotal);

  return (
    <>
      <div className="gm">
        <div className="gm-body">
          <main className="gm-main">
            {layout === "present" && (
              <div className="gm-stage is-present">
                <div className="gm-tile gm-presenting">
                  <div ref={screenEl} className="gm-screen" />
                  <div className="gm-present-bar">
                    <Icon name="present" size={18} />
                    <span>You're presenting to the assistant</span>
                    <button onClick={unshare}>Stop presenting</button>
                  </div>
                </div>
                <div className="gm-strip">{others}{selfTile}</div>
              </div>
            )}
            {layout === "solo" && (
              <div className="gm-stage is-solo">
                {aiTile}
                <div className="gm-pip">{selfTile}</div>
              </div>
            )}
            {layout === "grid" && <div className="gm-stage is-grid">{others}{selfTile}</div>}

            {notices.length > 0 && <div className="gm-notices">{notices}</div>}

            {sharing && masked && <MaskedPeek sid={sid} masked={masked} />}

            {captions && captionAt > 0 && last && (
              <div className={`gm-captions ${layout === "solo" ? "beside-pip" : ""}`}>
                <span className="gm-cap-face">
                  {last.role === "ai" ? <span className="gm-mini-ai"><AiPerson level={aiLevel} /></span> : <Avatar name={who(last.role)} size="sm" />}
                </span>
                <div>
                  <b>{last.role === "customer" ? "You" : who(last.role)}</b>
                  <p>{captionTail(last.text)}</p>
                </div>
              </div>
            )}

            <div className="gm-floats" aria-hidden="true">
              {floats.map((f) => <span key={f.id} style={{ "--x": `${f.x}px` } as CSSProperties}>{f.emoji}</span>)}
            </div>

            {(error || info) && (
              <div className={`gm-snack ${error ? "is-error" : ""}`} role={error ? "alert" : "status"}>
                {error && <Icon name="error" size={20} />}
                <span>{error || info}</span>
                <button aria-label="Dismiss" onClick={() => { setError(""); setInfo(""); }}><Icon name="close" size={18} /></button>
              </div>
            )}
          </main>

          {panel && (
            <aside className="gm-panel" aria-label={PANELS.find((p) => p.id === panel)!.label}>
              <header className="gm-panel-head">
                <h2>{PANELS.find((p) => p.id === panel)!.label}</h2>
                <button className="gm-x" aria-label="Close" onClick={() => setPanel(null)}><Icon name="close" /></button>
              </header>

              {panel === "steps" && (
                <div className="gm-panel-body">
                  <h3 className="gm-guide-title">{guide ? guide.title : "Your steps"}</h3>
                  {guide && stepsTotal > 0 && (
                    <div className="gm-progress" aria-label={`${stepsDone} of ${stepsTotal} steps done`}>
                      <div className="gm-progress-label">
                        {session.mode === "done" ? "All steps done" : `Step ${Math.min(stepsDone + 1, stepsTotal)} of ${stepsTotal}`}
                      </div>
                      <div className="gm-progress-track"><i style={{ width: `${(stepsDone / stepsTotal) * 100}%` }} /></div>
                    </div>
                  )}
                  <Steps session={session} guide={guide} />
                  <Highlight session={session} />
                  {runs.find((r) => r.graph === "investigate" && r.status === "running") && (
                    <AgentGraph run={runs.find((r) => r.graph === "investigate" && r.status === "running")!} compact />
                  )}
                  {session.ticket && (
                    <div className="gm-ticket">Ticket <b>{session.ticket.key || session.ticket.local_id}</b> created</div>
                  )}
                </div>
              )}

              {panel === "chat" && (
                <>
                  <div className="gm-panel-body gm-chat">
                    <p className="gm-chat-note">Messages go to the assistant{humanIn ? " and the specialist" : ""}. What's
                      said out loud shows up here too.</p>
                    <ChatList lines={lines} who={(r) => (r === "customer" ? "You" : who(r))} />
                  </div>
                  <form className="gm-chatbox" onSubmit={sendTyped}>
                    <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Send a message" aria-label="Message to the assistant" />
                    <button type="submit" aria-label="Send" disabled={!typed.trim()}><Icon name="send" size={20} /></button>
                  </form>
                </>
              )}

              {panel === "people" && (
                <div className="gm-panel-body">
                  <div className="gm-people-head">In the call <span>{people}</span></div>
                  <ul className="gm-people">
                    <Person name={`${me} (You)`} sub={sharing ? "Presenting" : undefined} muted={muted} speaking={meSpeaking && !muted}
                            face={<Avatar name={me} size="sm" />} />
                    <Person name={assistant} sub="AI implementation engineer" speaking={aiSpeaking}
                            face={<span className="gm-mini-ai"><AiPerson level={aiLevel} /></span>} />
                    {humanIn && <Person name={specialist} sub="Specialist" speaking={humanSpeaking} face={<Avatar name={specialist} size="sm" />} />}
                    {bot && <Person name={bot} sub="Your bot" face={<Avatar name={bot} size="sm" />} />}
                  </ul>
                </div>
              )}

              {panel === "info" && (
                <div className="gm-panel-body">
                  <section className="gm-sec">
                    <h3>Joining info</h3>
                    <p className="gm-link">{location.host}{location.pathname}</p>
                    <button className="gm-text-btn" onClick={copyLink}><Icon name="copy" size={18} /> Copy joining info</button>
                  </section>
                  <section className="gm-sec">
                    <h3>Topic</h3>
                    <p>{topic}</p>
                  </section>
                  <section className="gm-sec">
                    <h3>Assistant's language</h3>
                    <LangPicker sid={sid} value={session.language} onError={setError} />
                    <p className="gm-note">Switches right away, even in the middle of the call.</p>
                  </section>
                  <section className="gm-sec">
                    <h3>On-screen highlighter</h3>
                    <p className="gm-status"><span className={`gm-dot ${pointerConnected ? "on" : ""}`} />
                      {pointerConnected ? "Connected" : extensionVersion ? "Connecting to this meeting…" : "Not connected"}</p>
                    <p className="gm-note">{pointerConnected
                      ? "Ask \"where is it?\" and the assistant puts a border around it on your screen."
                      : "Highlights on your screen need the ImplementAI Pointer extension. Without it, use Keep steps on top (in More options)."}</p>
                    <button className="gm-text-btn" onClick={testHighlight}><Icon name="target" size={18} /> Test highlight</button>
                  </section>
                  <section className="gm-sec">
                    <h3>Privacy</h3>
                    <p className="gm-note">Your camera stays on this device: the assistant sees the screen you present, not you.
                      It never clicks for you.</p>
                  </section>
                </div>
              )}
            </aside>
          )}
        </div>

        <footer className="gm-bar">
          <div className="gm-bar-left">
            <span>{clock(now)}</span>
            <span className="gm-sep" />
            <span className="gm-title">{topic}</span>
          </div>

          <div className="gm-bar-center">
            <div className="gm-pair">
              <button className="gm-chev" aria-label="Microphone options" aria-expanded={menu === "mic"} onClick={() => openDevices("mic")}>
                <Icon name="up" size={20} />
              </button>
              <button className={`gm-btn ${muted ? "is-off" : ""}`} onClick={toggleMute}
                      aria-label={muted ? "Turn on microphone" : "Turn off microphone"}
                      data-tip={`${muted ? "Turn on" : "Turn off"} microphone (${KEY} + D)`}>
                <Icon name={muted ? "micOff" : "mic"} />
              </button>
              {menu === "mic" && (
                <DeviceMenu title="Microphone" items={devices.filter((d) => d.kind === "audioinput")} current={micId} onPick={pickMic} />
              )}
            </div>

            <div className="gm-pair">
              <button className="gm-chev" aria-label="Camera options" aria-expanded={menu === "cam"} onClick={() => openDevices("cam")}>
                <Icon name="up" size={20} />
              </button>
              <button className={`gm-btn ${cam.on || cam.starting ? "" : "is-off"}`} onClick={toggleCam}
                      aria-label={cam.on ? "Turn off camera" : "Turn on camera"}
                      data-tip={`${cam.on ? "Turn off" : "Turn on"} camera (${KEY} + E)`}>
                <Icon name={cam.on || cam.starting ? "cam" : "camOff"} />
              </button>
              {menu === "cam" && (
                <DeviceMenu title="Camera" items={devices.filter((d) => d.kind === "videoinput")} current={cam.deviceId} onPick={pickCam} />
              )}
            </div>

            {floating.supported && (
              <button className={`gm-btn gm-opt ${floating.win ? "is-on" : ""}`} aria-pressed={!!floating.win}
                      onClick={() => (floating.win ? floating.close() : void floating.open().catch(() => {}))}
                      aria-label="Pop out the call" data-tip={floating.win ? "Close the floating call" : "Pop out: keep the call on top of other tabs"}>
                <Icon name="popout" />
              </button>
            )}

            <button className={`gm-btn gm-opt ${captions ? "is-on" : ""}`} aria-pressed={captions} onClick={() => setCaptions((c) => !c)}
                    aria-label="Captions" data-tip={captions ? "Turn off captions" : "Turn on captions"}>
              <Icon name="cc" />
            </button>

            <div className="gm-anchor gm-opt">
              <button className={`gm-btn ${menu === "react" ? "is-on" : ""}`} aria-expanded={menu === "react"}
                      onClick={() => setMenu(menu === "react" ? null : "react")} aria-label="Send a reaction" data-tip="Send a reaction">
                <Icon name="mood" />
              </button>
              {menu === "react" && (
                <div className="gm-pop gm-emojis" role="menu" aria-label="Reactions">
                  {REACTIONS.map((e) => <button key={e} role="menuitem" onClick={() => react(e)} aria-label={`React ${e}`}>{e}</button>)}
                </div>
              )}
            </div>

            <div className="gm-anchor">
              {/* A first-time user can't miss it: once the AI wants to see the screen, an arrow points at Present. */}
              {!sharing && session.agent_id && session.phase !== "confirm" && session.mode !== "done" && (
                <div className="gm-attn" aria-hidden="true">
                  <span>Click here to show your screen</span>
                  <svg viewBox="0 0 32 40" width="32" height="40"><path d="M10 2h12v20h8L16 38 2 22h8z" fill="#ef4444" stroke="#fff" strokeWidth="2" strokeLinejoin="round" /></svg>
                </div>)}
              <button className={`gm-btn ${sharing ? "is-on" : ""} ${!sharing && session.agent_id && session.phase !== "confirm" ? "is-attn" : ""}`}
                      onClick={sharing ? unshare : share}
                      aria-label={sharing ? "Stop presenting" : "Present now"} data-tip={sharing ? "Stop presenting" : "Present now"}>
                <Icon name={sharing ? "presentOff" : "present"} />
              </button>
            </div>

            <button className={`gm-btn ${hand ? "is-on" : ""}`} aria-pressed={hand} onClick={raiseHand}
                    aria-label="Raise hand to talk to a person" data-tip={hand ? "A specialist is on the way" : "Raise hand: talk to a person"}>
              <Icon name="hand" />
            </button>

            <div className="gm-anchor">
              <button className={`gm-btn ${menu === "more" ? "is-on" : ""}`} aria-expanded={menu === "more"} aria-label="More options"
                      onClick={() => setMenu(menu === "more" ? null : "more")} data-tip="More options">
                <Icon name="more" />
              </button>
              {menu === "more" && (
                <div className="gm-pop gm-menu" role="menu" aria-label="More options">
                  {floating.supported && !floating.win && (
                    <MenuItem icon="popout" onClick={() => { setMenu(null); void floating.open().catch(() => {}); }}>Pop out the call (stays on top)</MenuItem>
                  )}
                  <MenuItem icon="target" onClick={testHighlight}>Test the on-screen highlight</MenuItem>
                  <MenuItem icon="hand" onClick={raiseHand}>Talk to a person</MenuItem>
                  <MenuItem icon="language" onClick={() => { setMenu(null); setPanel("info"); }}>Change the assistant's language</MenuItem>
                  {session.report && <MenuItem icon="report" onClick={() => { setMenu(null); setShowReport(true); }}>Session report</MenuItem>}
                </div>
              )}
            </div>

            <button className="gm-btn gm-leave" onClick={leave} aria-label="Leave call" data-tip="Leave call">
              <Icon name="callEnd" />
            </button>
          </div>

          <div className="gm-bar-right">
            {PANELS.map((p) => (
              <button key={p.id} className={`gm-ibtn ${panel === p.id ? "is-on" : ""}`} aria-pressed={panel === p.id}
                      aria-label={p.label} data-tip={p.label} onClick={() => setPanel(panel === p.id ? null : p.id)}>
                <Icon name={p.icon} />
                {p.id === "people" && <span className="gm-count">{people}</span>}
              </button>
            ))}
          </div>
        </footer>

        {menu && <div className="gm-scrim" onClick={() => setMenu(null)} />}
      </div>

      {floating.win && (
        <FloatingHelper win={floating.win} session={session} guide={guide} assistant={assistant} me={me}
                        aiLevel={aiLevel} aiSpeaking={aiSpeaking && aiHere} face={face}
                        camStream={cam.stream} meSpeaking={meSpeaking} muted={muted} sharing={sharing} copy={copy}
                        peek={sharing && masked ? <MaskedPeek sid={sid} masked={masked} compact /> : null}
                        onMute={() => void toggleMute()} onStopShare={() => void unshare()} onLeave={() => void leave()} />
      )}
      {reportModal}
    </>
  );
}

function captionTail(text: string) {
  if (text.length <= 220) return text;
  const cut = text.slice(-220);
  return "…" + cut.slice(cut.indexOf(" ") + 1);
}

export function Logo() {
  return (
    <div className="gm-logo">
      <span className="gm-logo-mark"><Icon name="sparkle" size={18} /></span>
      <span>ImplementAI</span>
    </div>
  );
}

export function Avatar({ name, size = "lg" }: { name: string; size?: "sm" | "lg" }) {
  return <span className={`gm-avatar ${size}`} style={{ background: colorFor(name) }} aria-hidden="true">{initialOf(name)}</span>;
}

function FaceVideo({ track }: { track: IRemoteVideoTrack }) {
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (el.current) track.play(el.current, { fit: "cover" });
    return () => { try { track.stop(); } catch { /* already gone */ } };
  }, [track]);
  return <div ref={el} className="gm-video gm-face" aria-label="The AI engineer's face" />;
}

export function SelfVideo({ stream }: { stream: MediaStream }) {
  const el = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    if (el.current && el.current.srcObject !== stream) el.current.srcObject = stream;
  }, [stream]);
  return <video ref={el} className="gm-video is-mirror" autoPlay playsInline muted aria-label="Your camera" />;
}

export function Tile({ name, tag, speaking, muted, className = "", children }: {
  name: string; tag?: boolean; speaking?: boolean; muted?: boolean; className?: string; children: ReactNode;
}) {
  return (
    <div className={`gm-tile ${speaking ? "is-speaking" : ""} ${className}`}>
      {children}
      <div className="gm-tile-name">
        <span>{name}</span>
        {tag && <span className="gm-ai-tag"><Icon name="sparkle" size={12} />AI</span>}
      </div>
      {muted ? <span className="gm-tile-mic" aria-label="Muted"><Icon name="micOff" size={16} /></span>
        : speaking ? <Bars /> : null}
    </div>
  );
}

export function Bars() {
  return <span className="gm-bars" aria-hidden="true"><i /><i /><i /></span>;
}

export function Notice({ icon, busy, action, children }: {
  icon?: IconName; busy?: boolean; action?: { label: string; onClick: () => void }; children: ReactNode;
}) {
  return (
    <div className="gm-notice" role="status">
      {busy ? <span className="gm-spinner light" /> : icon ? <Icon name={icon} size={18} /> : null}
      <span className="gm-notice-text">{children}</span>
      {action && <button onClick={action.onClick}>{action.label}</button>}
    </div>
  );
}

function MenuItem({ icon, onClick, children }: { icon: IconName; onClick: () => void; children: ReactNode }) {
  return (
    <button className="gm-pop-item" role="menuitem" onClick={onClick}>
      <Icon name={icon} size={20} />
      <span>{children}</span>
    </button>
  );
}

function DeviceMenu({ title, items, current, onPick }: {
  title: string; items: MediaDeviceInfo[]; current?: string; onPick: (id: string) => void;
}) {
  return (
    <div className="gm-pop gm-menu gm-devices" role="menu" aria-label={title}>
      <div className="gm-pop-title">{title}</div>
      {items.length === 0 && <div className="gm-pop-empty">No {title.toLowerCase()} found</div>}
      {items.map((d, i) => (
        <button key={d.deviceId || i} className="gm-pop-item" role="menuitemradio" aria-checked={d.deviceId === current}
                onClick={() => onPick(d.deviceId)}>
          <span className="gm-pop-check">{d.deviceId === current && <Icon name="check" size={18} />}</span>
          <span>{d.label || `${title} ${i + 1}`}</span>
        </button>
      ))}
    </div>
  );
}

export function Person({ name, sub, face, muted, speaking }: {
  name: string; sub?: string; face: ReactNode; muted?: boolean; speaking?: boolean;
}) {
  return (
    <li className="gm-person">
      {face}
      <div className="gm-person-text"><b>{name}</b>{sub && <span>{sub}</span>}</div>
      <span className="gm-person-mic">
        {muted ? <Icon name="micOff" size={20} /> : speaking ? <Bars /> : <Icon name="mic" size={20} />}
      </span>
    </li>
  );
}

export function ChatList({ lines, who }: { lines: Line[]; who: (role: string) => string }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (box.current) box.current.scrollTop = box.current.scrollHeight; }, [lines.length]);
  if (!lines.length) return <div className="gm-empty">No messages yet. What you and the assistant say appears here.</div>;
  return (
    <div className="gm-msgs" ref={box}>
      {lines.map((l, i) => {
        const head = i === 0 || lines[i - 1].role !== l.role;
        return (
          <div key={i} className={`gm-msg ${head ? "has-head" : ""} ${l.role === "ai" ? "is-ai" : ""}`}>
            {head && (
              <div className="gm-msg-head">
                <b>{who(l.role)}</b>
                <time>{new Date(l.ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</time>
              </div>
            )}
            <p>{l.text}</p>
            {l.role === "ai" && fromLine(l.text).map((t) => <CopyCard key={t} copy={{ text: t }} compact />)}
          </div>
        );
      })}
    </div>
  );
}
