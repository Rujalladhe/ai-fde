/**
 * Call fn every `ms` milliseconds, also while this tab is in the background.
 *
 * The meeting tab is behind the product's tab for most of a call, and Chrome slows a background tab's own timers.
 * The voice loop (who is talking, the AI's mouth in the floating call box, talking over the AI) needs its 20 ms
 * slices then too (Rujal, 8e9b1b94: "in the small box his lips don't move"). A tiny worker keeps time instead: its
 * timer isn't slowed, and its messages wake this page. Falls back to a plain timer if workers aren't allowed.
 */
export function every(ms: number, fn: () => void): () => void {
  try {
    const src = `const t = setInterval(() => postMessage(0), ${Math.max(4, ms)}); onmessage = () => { clearInterval(t); close(); };`;
    const url = URL.createObjectURL(new Blob([src], { type: "text/javascript" }));
    const worker = new Worker(url);
    URL.revokeObjectURL(url);
    worker.onmessage = () => fn();
    return () => { try { worker.postMessage("stop"); worker.terminate(); } catch { /* already gone */ } };
  } catch {
    const id = window.setInterval(fn, ms);
    return () => window.clearInterval(id);
  }
}
