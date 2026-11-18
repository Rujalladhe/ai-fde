import { teamKey } from "./api";

/** Grab frames from the shared screen, send to the backend (OCR + vision) when the screen changes. */
export function startFrameCapture(track: MediaStreamTrack, sid: string, everyMs = 1500) {
  const video = document.createElement("video");
  video.muted = true;
  video.playsInline = true;
  video.srcObject = new MediaStream([track]);
  video.play().catch(() => {});
  const canvas = document.createElement("canvas");
  const tiny = document.createElement("canvas");
  tiny.width = 64; tiny.height = 36;
  let last: Uint8ClampedArray | null = null;
  let lastSent = 0;
  let busy = false;

  const tick = async () => {
    if (busy || !video.videoWidth) return;
    const tctx = tiny.getContext("2d", { willReadFrequently: true })!;
    tctx.drawImage(video, 0, 0, 64, 36);
    const px = tctx.getImageData(0, 0, 64, 36).data;
    let diff = Infinity;
    if (last) { diff = 0; for (let i = 0; i < px.length; i += 4) diff += Math.abs(px[i] - last[i]); }
    const stale = Date.now() - lastSent > 5000;
    if (diff < 300 && !stale) return;          // nothing visibly changed
    last = px;
    const scale = Math.min(1, 1600 / video.videoWidth);
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    canvas.getContext("2d")!.drawImage(video, 0, 0, canvas.width, canvas.height);
    const blob: Blob | null = await new Promise((r) => canvas.toBlob(r, "image/jpeg", 0.82));
    if (!blob) return;
    busy = true;
    try {
      const fd = new FormData();
      fd.append("file", blob, "frame.jpg");
      const key = teamKey();
      await fetch(`/api/sessions/${sid}/frame`, { method: "POST", body: fd, headers: key ? { "X-Team-Key": key } : {} });
      lastSent = Date.now();
    } catch {} finally { busy = false; }
  };
  const id = window.setInterval(tick, everyMs);
  return () => { window.clearInterval(id); video.srcObject = null; };
}
