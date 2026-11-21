# Agora Console map: every page and button (checked live, 20 Nov 2026)

**Agora Console, where it is:** The console is at console.agora.io (sign-in on sso2.agora.io with email and password, Google or GitHub). This map was read page by page from the live classic console on 20 Nov 2026. The top bar has a sidebar toggle, the Project dropdown (for example "Default Project"), the breadcrumb, a Concierge button and a help (?) icon. A floating avatar bubble at the bottom right also opens Concierge.

**Agora Console, sidebar:** Home. BUILD: Agents (/agents), RTC Services (/rtc-services), Webhooks (/webhooks). LAUNCH: Outbound Campaigns (/telephony/campaigns). OBSERVE: Agent Analytics (/agent-analytics), Agora Analytics (external, analytics-lab.agora.io). AGENT RESOURCES: Model Credentials (/credentials), Phone Numbers (/telephony/phone-numbers). A "New Agent Studio" card ("Lowest latency, friendlier, all in one place. Try the Preview") opens /v3/agents. ACCOUNT: Usage, Projects, Billing, Subscriptions. At the bottom: the bell (notifications) and your name (user menu).

**Agora Console, user menu:** Click your name at the bottom of the sidebar: Profile, Extensions, RESTful API Keys (Customer ID and Customer Secret for the REST API), Analytics Credentials, Settings, Language, Get Support, Theme, Back to classic console, Sign out.

**Agora Console, Home page:** Two cards at the top. Conversational AI ("Make your agent speak"): Start from code, Open Agent Studio. RTC ("Build, manage, and monitor real-time experiences"): Manage RTC, Voice Calling, One-to-One Call, Group Call, Live Streaming. Below: Project details with a Fields / .env toggle, App ID (copy icon), Certificate (hidden, Reveal) and Manage credentials. Account quotas ("Package quotas shared across all projects", View usage, Billing): RTC monthly minutes (Free Plan, 10K), Signaling monthly messages (Free Plan, 1M) and Conversational AI free minutes (300).

**Agora Console, free minutes on this account:** On 21 Nov 2026 we moved to a new Agora account, because the first one had used all 300 free Conversational AI minutes (300 / 300, red bar). The new account's Home quota card showed Conversational AI free minutes 0 / 300, RTC 0 / 10K minutes and Signaling 0 / 1M messages, all on the Free Plan (usage shows about 2 hours late). After the 300 free agent minutes, Agora charges per agent minute, so billing must be set up or agents can stop starting.

**Agora Console, Agents page:** "Create and manage conversational voice AI agents." A V3 "Preview Pass" banner ("Before you hit Create: the new Studio is open", Build it in Preview), Search by Agent, + Create Agent. Columns: Agent, Agent ID (copy icon), Project / App ID, Last Published, Last Edited, Status (Live), Action. Footer: "Prefer code? Start in code". Agents on this account: PizzaCo Hindi Bot (Live, Agent ID 079ba6ac...ccca).

**Agora Console, agent row menu:** The "..." in the Action column opens: Edit Agent, Pause Agent, Duplicate, Rename, Open in new tab, Embed Agent, Delete (red). Pause Agent stops a live agent from answering without deleting it. Embed Agent gives a snippet to put the agent on a web page.

**Agora Console, RTC Services page:** "Enable and configure the RTC services for this project." Each product is a card with an on/off switch and a settings icon. Intelligence: Conversational AI Engine ("Build AI-powered voice and video agents with realtime conversational capabilities") and Real-Time Speech-to-Text. Media Services: Cloud Recording, Cloud Transcoding, Media Push, Video Screenshot Upload, Media Gateway, Media Pull. Messaging & Signaling: Signaling, Chat (Open Chat Console). Collaboration: Whiteboard, Flexible Classroom. Infrastructure: Cloud Proxy, Co-host Authentication ("Certificate required").

**Agora Console, Conversational AI Engine switch:** If the Conversational AI Engine is off in RTC Services, agents cannot start; the API answers with the reason ServiceNotEnabled. It is the first thing to check when Start Call never connects.

**Agora Console, Webhooks page:** "Review endpoints, delivery health, and outbound event behavior." Filter "All · 0" and New Webhook. Empty state: "No webhooks yet. Create a webhook to receive event callbacks." A webhook sends events (agent joined, left, errors, history) to your server.

**Agora Console, Projects page:** "View and manage all projects in your account." Create project; columns Favorite, Name, App ID, Type, Status, Actions. This account has one Standard, Active project: "Default Project" (current). Agents, phone numbers, credentials and campaigns belong to one project: switch with the Project dropdown at the top. A common mistake is looking for an agent in the wrong project.

**Agora Console, Concierge:** Concierge is Agora's own AI assistant, a side panel for the current project: "How can I help?" with quick actions Create an agent, Diagnose a problem, Review recent calls, Test an agent, and a box "Ask Concierge to help with your current project". It warns that AI can make mistakes.

**Agora Console, V3 Agent Studio preview:** /v3/agents shows a banner "You're in the Agent Studio Preview. Need the classic Studio? Switch back". It has its own agent list (classic agents are not shown there), "Secrets" instead of Model Credentials and no Outbound Campaigns in the sidebar. Create agent asks what it does: Inbound ("Answers calls to your number"), Outbound ("Calls your contacts from your number") or API ("Talks to people inside your app"). Our demo uses the classic console.

Sources: console.agora.io, read live on 20 Nov 2026 (Home, Agents, RTC Services, Webhooks, Projects, user menu, Concierge, /v3/agents); the new account's Home, Projects, Agents and Webhooks read again on 21 Nov 2026.
