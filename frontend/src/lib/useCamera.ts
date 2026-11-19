import { useEffect, useRef, useState } from "react";

/**
 * The customer's own camera, for their self-view (like Google Meet). It stays on this device: an Agora connection
 * sends one video, and that one is the shared screen the AI reads. Turning it off releases the camera (light off).
 */
export function useCamera() {
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const live = useRef<MediaStream | null>(null);
  const gen = useRef(0);   // a start that finishes after a newer start/stop releases its camera at once

  const release = () => {
    live.current?.getTracks().forEach((t) => t.stop());
    live.current = null;
  };

  const stop = () => {
    gen.current++;
    release();
    setStream(null);
    setStarting(false);
  };

  const start = async (deviceId?: string) => {
    const my = ++gen.current;
    release();
    setStarting(true);
    setError("");
    try {
      const s = await navigator.mediaDevices.getUserMedia({
        video: { ...(deviceId ? { deviceId: { exact: deviceId } } : { facingMode: "user" }), width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false,
      });
      if (my !== gen.current) { s.getTracks().forEach((t) => t.stop()); return; }
      s.getVideoTracks()[0]?.addEventListener("ended", () => { if (live.current === s) stop(); });   // unplugged
      live.current = s;
      setStream(s);
    } catch (e: any) {
      if (my !== gen.current) return;
      setError(e?.name === "NotAllowedError" ? "Camera is blocked" : e?.name === "NotFoundError" ? "No camera found" : "Camera is unavailable");
      setStream(null);
    } finally {
      if (my === gen.current) setStarting(false);
    }
  };

  useEffect(() => () => { gen.current++; release(); }, []);

  let deviceId: string | undefined;
  try { deviceId = stream?.getVideoTracks()[0]?.getSettings().deviceId; } catch { deviceId = undefined; }
  return {
    stream, starting, error, deviceId, on: !!stream, start, stop,
    toggle: () => { if (stream || starting) stop(); else void start(); },
  };
}
