/** Grab frames from the shared screen and send them to the backend (OCR + vision) the moment the screen changes.
 *  Checks every 400 ms on a 64x36 thumbnail (cheap). A real change uploads a frame (one at a time); tiny changes
 *  (the mouse moving) only send a small "motion" number, so the AI can tell a customer who is searching around. */
export function startFrameCapture(track: MediaStreamTrack, sid: string, everyMs = 400) {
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
  let lastMotion = 0;
  let motionAcc = 0;
  let busy = false;

  const tick = async () => {
    if (!video.videoWidth) return;
    const tctx = tiny.getContext("2d", { willReadFrequently: true })!;
    tctx.drawImage(video, 0, 0, 64, 36);
    const px = tctx.getImageData(0, 0, 64, 36).data;
    let diff = Infinity;
    if (last) { diff = 0; for (let i = 0; i < px.length; i += 4) diff += Math.abs(px[i] - last[i]); }
    const stale = Date.now() - lastSent > 5000;
    if (diff < 300 && !stale) {
      // Not a new screen. Small differences = the mouse is moving; report it every 2 s (no image).
      if (diff > 15) motionAcc += diff;
      if (Date.now() - lastMotion > 2000) {
        lastMotion = Date.now();
        const score = motionAcc; motionAcc = 0;
        fetch(`/api/sessions/${sid}/motion`, { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ score }) }).catch(() => {});
      }
      if (diff < 15) last = px;
      return;
    }
    if (busy) return;                        // one upload at a time; the next tick catches the newest screen
    last = px;
    const capturedAt = Date.now();
    const scale = Math.min(1, 1280 / video.videoWidth);
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    canvas.getContext("2d")!.drawImage(video, 0, 0, canvas.width, canvas.height);
    const blob: Blob | null = await new Promise((r) => canvas.toBlob(r, "image/jpeg", 0.75));
    if (!blob) return;
    busy = true;
    try {
      const fd = new FormData();
      fd.append("file", blob, "frame.jpg");
      fd.append("captured_at", String(capturedAt));
      await fetch(`/api/sessions/${sid}/frame`, { method: "POST", body: fd });
      lastSent = Date.now();
    } catch {} finally { busy = false; }
  };
  const id = window.setInterval(tick, everyMs);
  return () => { window.clearInterval(id); video.srcObject = null; };
}
