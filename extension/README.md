# ImplementAI Pointer (Chrome extension) 0.9.2

The AI's eyes and pointer on the customer's real browser. Works on **any website**; the SaaS product changes nothing.

**What the customer sees** (only when it helps: they're confused, ask where, click the wrong thing or get stuck;
every instruction with `POINTER_ALWAYS=true`):
- the page dims around the button, a red circle pulses on it, a big arrow bounces towards it, and a label says
  "Click here" (in the customer's language) with "Step 2 of 6";
- a green tick when they get it right, a red cross where they clicked wrong;
- for a tab to go to or close: that tab becomes a red, blinking tab group in Chrome's tab strip ("👉 CLICK THIS TAB" /
  "✕ CLOSE THIS TAB"), its title flashes, and an arrow at the top of the page points up at the tab strip;
- if they're stuck, the arrow grows and bounces harder.

**What the AI learns** (so the customer never has to say "done"):
- tabs: opened, closed, switched to, new address (including in-app navigation), the window losing focus, and the
  list of open tabs after every change;
- clicks: on the button we pointed at, or anything else (and whether it navigates);
- typing: once they pause for 1.5 s, press Enter or leave the field. Password, secret, token, key, OTP and PIN fields
  never send their value;
- dropdowns, checkboxes and switches; popups opening and closing; the mouse resting on the right button;
- the page's text, positions and states (so the AI doesn't have to OCR the screen);
- whether their hand is on the mouse or keyboard: "busy", then "idle" after 1 s without input (2 s after typing; not
  while a button is held or the page is still changing), which is when the AI checks whether the step is done.

ImplementAI's own pages (the meeting, the specialist view) are never read, pointed at or reported.

**The specialist's tap** (0.9.2): on the specialist view (`/agent/<id>`, phone or laptop) the specialist pinches to
zoom into the customer's screen and taps a button. The server works out where that is on the customer's page (the
page's own words matched to the shared screen's words, one scale for both directions), and the extension draws the
red circle and arrow on whatever is at that spot: a button, a link, a field, an icon with no text (on a big empty
area, a circle on the spot). It says back what it circled, so the specialist's copy shows the same red box. Only on
the page the tap was made on; on another page it looks for the tapped words instead. A tap on one of the customer's
browser tabs turns that tab red. After updating, **reload ↻ the extension** in `chrome://extensions`; until then the
old version still points by the tapped words, but not at icons without text.

Install (developer mode):
1. Open `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and choose this `extension/` folder (or **reload ↻** it after an update, and accept the
   "tab groups" permission).
3. Open your meeting link (`/meet/<id>`). The meeting page tells the extension which meeting it's in. The meeting's
   details panel shows **Connected** once the server confirms the extension is listening to *this* meeting.

The pointer finds the element by its visible text and checks it the way Playwright checks a click target: visible,
not covered (the element under its centre must be it or inside it), inside the open popup if there is one, and not
moving (two equal animation frames) before it's drawn. It follows the element as the page scrolls or re-renders,
moves into a popup that covers it (or hides rather than point at something covered), waits up to 30 s for it to
appear, and stays until the step is done (at most 2 minutes). It sits in the browser's top layer and never blocks a
click. No guessing from the shared screen's pixels: with a whole-window share they don't match the page.
