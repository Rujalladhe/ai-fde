import { withKey } from "./api";

/** Grab frames from the shared screen and send them to the backend (OCR + vision) the moment the screen changes.
 *  Checks every 250 ms on a 64x36 thumbnail (cheap). A real change uploads a frame (one at a time); tiny changes
 *  (the mouse moving) only send a small "motion" number, so the AI can tell a customer who is searching around. */
export function startFrameCapture(track: MediaStreamTrack, sid: string, everyMs = 250) {
  const video = document.createElement("video");
  video.muted = true;
  video.playsInline = true;
  video.srcObject = new MediaStream([track]);
  video.play().catch(() => {});
  const canvas = document.createElement("canvas");
  const tiny = document.createElement("canvas");
  tiny.width = 64; tiny.height = 36;
  let last: Uint8ClampedArray | null = null;
  let uploaded: Uint8ClampedArray | null = null;   // the thumbnail of the last frame the AI got
  let stillTicks = 0;
  let lastSent = 0;
  let lastMotion = 0;
  let motionAcc = 0;
  let busy = false;

  const tick = async () => {
    if (!video.videoWidth) return;
    const tctx = tiny.getContext("2d", { willReadFrequently: true })!;
    tctx.drawImage(video, 0, 0, 64, 36);
    const px = tctx.getImageData(0, 0, 64, 36).data;
    const delta = (a: Uint8ClampedArray | null) => {
      if (!a) return Infinity;
      let d = 0;
      for (let i = 0; i < px.length; i += 4) d += Math.abs(px[i] - a[i]);
      return d;
    };
    const diff = delta(last);
    const stale = Date.now() - lastSent > 5000;
    // A small change that has settled (typed a value, ticked a box, then the screen held still for 0.5 s): send it.
    // Measured: typing "Hindi" in a field is ~79 on this thumbnail and a checkbox ~41, under the 300 of a new screen,
    // so before this the AI saw them only on the 5 s refresh. That's the moment the hand stops: the AI checks then.
    stillTicks = diff < 15 ? stillTicks + 1 : 0;
    const settled = stillTicks >= 2 && delta(uploaded) > 40;
    if (diff < 300 && !stale && !settled) {
      // Not a new screen. Small differences = the mouse is moving; report it every 2 s (no image).
      if (diff > 15) motionAcc += diff;
      if (Date.now() - lastMotion > 2000) {
        lastMotion = Date.now();
        const score = motionAcc; motionAcc = 0;
        fetch(withKey(`/api/sessions/${sid}/motion`), { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ score }) }).catch(() => {});
      }
      if (diff < 15) last = px;
      return;
    }
    if (busy) return;                        // one upload at a time; the next tick catches the newest screen
    last = px;
    uploaded = px;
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
      await fetch(withKey(`/api/sessions/${sid}/frame`), { method: "POST", body: fd });   // through the public link too
      lastSent = Date.now();
    } catch {} finally { busy = false; }
  };
  const id = window.setInterval(tick, everyMs);
  return () => { window.clearInterval(id); video.srcObject = null; };
}
