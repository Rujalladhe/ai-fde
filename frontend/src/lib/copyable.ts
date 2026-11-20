import type { Expectation } from "./api";

/**
 * Text the customer has to type exactly (a voice ID, a greeting, a URL): shown with a Copy button so they paste it
 * instead of typing it by ear. Two sources:
 *  - the AI's instruction: instruct(expect="typed", value="Label=exact text")
 *  - what the AI says: a quoted bit after "type / enter / paste / write / likhiye" ("Type 'en-IN-aarav' in Voice ID").
 */
export type Copyable = { text: string; field?: string };

// A typing word, in English, Hindi and Hinglish: only "do it" forms. "लिखा है" / "likha hai" is "it says" (seen live,
// bf5ec77d: '"Phone Numbers" लिखा है' made a Copy card for "Phone Numbers").
const TYPE_WORD = new RegExp(
  "\\b(type|typing|enter|paste|write|fill in|put|input|likhiye|likhiyega|likhen|likhein|likho|likh\\s*do|likh\\s*dijiye|" +
  "daaliye|daliye|daalo|dalo|daal\\s*do|daal\\s*dijiye|bhariye|bharo|bhar\\s*do)\\b|" +
  "लिखिए|लिखें|लिखो|लिख\\s*दो|लिख\\s*दीजिए|टाइप|डालिए|डालें|डालो|डाल\\s*दो|डाल\\s*दीजिए|पेस्ट|भरिए|भरें|भरो|भर\\s*दो", "i");
// Quoted text. A single-quoted bit must start after a space/bracket and end before one, so "don't" isn't a quote.
const QUOTED = /"([^"\n]{1,300})"|“([^”\n]{1,300})”|‘([^’\n]{1,300})’|(?:^|(?<=[\s(:=,]))'([^'\n]{1,300})'(?=[\s.,!?;:)।]|$)/g;
// "click 'Save'" right before a quote: that quote is a button, not text to type.
const NOT_TYPED = /\b(click|press|tap|select|choose|open|pick|go to|switch)\b[^.?!।]{0,12}$|क्लिक\S*\s*$|चुन\S*\s*$/i;

const norm = (s: string) => s.trim().toLowerCase();

/** What to type, from the AI's instruction: "Greeting=Namaste!" -> {field: "Greeting", text: "Namaste!"}. */
export function fromExpect(e: Expectation | null | undefined): Copyable | null {
  if (!e || e.kind !== "typed") return null;
  const i = e.value.indexOf("=");
  if (i < 0) return null;
  const text = e.value.slice(i + 1).trim();
  const field = e.value.slice(0, i).trim();
  return text ? { text, field: field || undefined } : null;
}

/** What to type, from a line the AI said: the quoted bits after a typing word, in the same sentence. */
export function fromLine(line: string, skip: string[] = []): string[] {
  if (!line || !TYPE_WORD.test(line)) return [];
  const quotes = [...line.matchAll(QUOTED)];
  // The line with every quote blanked out: a "!" or a typing word inside a quote doesn't count.
  let masked = line;
  for (const m of quotes) {
    const at = m.index ?? 0;
    masked = masked.slice(0, at) + "_".repeat(m[0].length) + masked.slice(at + m[0].length);
  }
  const out: string[] = [];
  for (const m of quotes) {
    const text = (m[1] ?? m[2] ?? m[3] ?? m[4] ?? "").trim();
    const at = m.index ?? 0;
    // This quote's sentence.
    const before = masked.slice(0, at);
    const start = Math.max(...[".", "?", "!", "।"].map((p) => before.lastIndexOf(p))) + 1;
    const endRel = masked.slice(at).search(/[.?!।](\s|$)/);
    const sentence = masked.slice(start, endRel < 0 ? undefined : at + endRel + 1);
    const verb = sentence.search(TYPE_WORD);
    if (!text || verb < 0) continue;
    // Hindi puts the verb last ("Voice ID में 'en-IN-aarav' लिखिए"): a quote before the verb counts there.
    const hindiOrder = /^([ऀ-ॿ]|likh|daal|dal|bhar)/i.test(sentence.slice(verb));
    if (!hindiOrder && at - start < verb) continue;
    if (NOT_TYPED.test(line.slice(Math.max(start, at - 24), at))) continue;
    if (skip.some((s) => norm(s) === norm(text)) || out.some((o) => norm(o) === norm(text))) continue;
    out.push(text);
  }
  return out;
}

/** The thing to copy right now: the AI's typed instruction, else the quoted text in its latest line. */
export function current(e: Expectation | null | undefined, lastAiLine: string | undefined): Copyable | null {
  const ex = fromExpect(e);
  if (ex) return ex;
  const field = e?.kind === "typed" ? e.value.trim() : undefined;
  const [text] = fromLine(lastAiLine || "", field ? [field] : []);
  return text ? { text, field } : null;
}

/** Copy to the clipboard from the given window (the floating box is its own window: it must copy from there). */
export async function copyText(text: string, win: Window = window): Promise<boolean> {
  try {
    await win.navigator.clipboard.writeText(text);
    return true;
  } catch {
    const doc = win.document;
    const ta = doc.createElement("textarea");
    ta.value = text;
    ta.style.cssText = "position:fixed;opacity:0;top:0;left:0";
    doc.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = doc.execCommand("copy"); } catch { ok = false; }
    ta.remove();
    return ok;
  }
}
