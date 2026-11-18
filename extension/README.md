# ImplementAI Pointer (Chrome extension)

Draws a pulsing **border** on the real page around the button the AI is talking about. There is no arrow and
no hover text. It works on **any website**, and the SaaS product does not need to change anything.

- The border appears **only when the customer asks**: "where is it?", "can you pinpoint Settings?", "I can't find…".
- When the customer clicks the bordered element, the AI says "Thanks for clicking! Let's move forward." and continues.
- If the element isn't on the page yet (still loading, or a different screen), it keeps looking for 20 seconds.

Install (developer mode):
1. Open `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and choose this `extension/` folder.
3. Open your meeting link (`/meet/<id>`). The meeting page tells the extension which meeting it's in, even if the
   app changed pages without a reload. The top bar of the meeting shows **🎯 Arrow on** once the server confirms the
   extension is listening to *this* meeting.

After updating the extension's files, click **reload ↻** in `chrome://extensions`, then reload the meeting tab.

The border appears in the tab you are working in. It finds the element by its visible text, puts the border on the
clickable element around that text, and hides after you click it or after 20 seconds.
