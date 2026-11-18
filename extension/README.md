# ImplementAI Pointer (Chrome extension)

Draws an animated arrow on the real page at the button the AI is talking about. It works on **any website**.
The SaaS product does not need to change anything.

Install (developer mode):
1. Open `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and choose this `extension/` folder.
3. Open your meeting link (`/meet/<id>`). The meeting page tells the extension which meeting it's in, even if the
   app changed pages without a reload. The top bar of the meeting shows **🎯 Arrow on** once the server confirms the
   extension is listening to *this* meeting.

After updating the extension's files, click **reload ↻** in `chrome://extensions`, then reload the meeting tab.

The arrow appears in the tab you are working in. It finds the element by its visible text, and it hides
after you click the element or after 15 seconds.
