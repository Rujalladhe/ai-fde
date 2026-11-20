"""Seed product packs. Everything product-specific is data: the engine has no product code paths."""

INVOICEFLOW = {
    "pack": {
        "_id": "invoiceflow",
        "name": "InvoiceFlow",
        "description": "Simple invoicing for small businesses.",
        "logo_url": "",
        "product_url": "/app",
        "screen_only": False,
        "default_account_id": "acme",
        "context": "InvoiceFlow left menu, top to bottom: Dashboard, Customers, Invoices, Recurring (badge New); Settings is "
                   "the last item at the bottom. Settings page title Workspace settings, tabs General and Email. Email tab: "
                   "Sender email, Sender name, Save changes (shows Settings saved). Invoices: New invoice -> Customer, Amount, "
                   "Create and send. Customers: Add customer -> Name, Email, Save customer. Recurring: New schedule -> "
                   "Customer, Amount, Repeat every, Create schedule. Verified sender domain: acme-invoices.com.",
        "tests": ["send_test_invoice", "first_invoice_sent", "recurring_created"],
        "experts": [
            {"topic": "email delivery", "name": "Rujal", "channel": "slack", "handle": ""},
            {"topic": "billing and payments", "name": "Rujal", "channel": "gmail", "handle": ""},
            {"topic": "anything else", "name": "Rujal", "channel": "teams", "handle": ""},
        ],
        "human": {"name": "Rujal", "email": "", "slack_id": "", "phone": ""},
        "jira_assignee_email": "",
        "github_repo": "",
        "docs": [],
    },
    "docs": [
        ("Email delivery and sender domains", """
InvoiceFlow sends every invoice by email from the address in Settings > Email > Sender email.

The sender email must use a verified domain. Acme's verified domain is acme-invoices.com, so the sender should be billing@acme-invoices.com.

If the sender uses a domain that is not verified, every invoice fails with the error "Sender domain ... is not verified". The invoice status shows Failed on the Invoices page.

Common mistakes: a typo in the domain (for example acme-invoces.com, missing the letter i), using .co instead of .com, or a space at the end.

To fix it: open Settings, open the Email tab, correct the Sender email, and press Save changes. Then send a test invoice to confirm delivery.
"""),
        ("Getting started with InvoiceFlow", """
1. Set your sender email in Settings > Email and press Save changes. Use an address on your verified domain.
2. Add your first customer on the Customers page with Add customer. Enter a name and an email, then Save customer.
3. Create your first invoice on the Invoices page with New invoice. Pick the customer, enter the amount, and press Create and send.
Your invoice appears in the list with status Sent.
"""),
        ("New feature: Recurring invoices", """
Recurring invoices send the same invoice automatically on a schedule, so you never forget to bill a regular customer.

Open Recurring in the left menu (marked New). Press New schedule, pick the customer, enter the amount, choose Repeat every (week or month), and press Create schedule.

The schedule appears in the list. The first invoice goes out on the next cycle. You can create as many schedules as you need.
"""),
    ],
    "guides": [
        {
            "_id": "invoiceflow-fix-delivery",
            "pack_id": "invoiceflow",
            "type": "fix",
            "title": "Invoices are not being delivered",
            "keywords": "invoice not sent delivered failed email customer did not receive",
            "account_id": "acme",
            "steps": [
                {
                    "title": "Open Settings",
                    "instruction": "Click Settings in the left menu.",
                    "simpler_hint": "Look at the menu on the left side. The last item says Settings. Click it.",
                    "where": "bottom of the left menu",
                    "target_text": "Settings",
                    "success_text": "Workspace settings",
                    "why": "That's where InvoiceFlow keeps the address your invoices are sent from, which is usually what breaks delivery.",
                    "mistakes": [],
                },
                {
                    "title": "Open the Email tab",
                    "instruction": "At the top of the settings page, click the Email tab.",
                    "simpler_hint": "Under the title Workspace settings there are two tabs, General and Email. Click Email.",
                    "where": "the tabs under the page title",
                    "target_text": "Email",
                    "success_text": "Sender email",
                    "page_text": "Workspace settings",
                    "why": "The Email tab holds your sender address, the one every invoice is sent from.",
                    "mistakes": [],
                },
                {
                    "title": "Fix the sender email",
                    "instruction": "Look at the Sender email box. It should be billing@acme-invoices.com. Correct it and press Save changes.",
                    "simpler_hint": "In the Sender email box, the word invoices is missing the letter i. Change it to billing@acme-invoices.com, then click the blue Save changes button.",
                    "where": "the Sender email box in the middle of the page",
                    "target_text": "Sender email",
                    "success_text": "Settings saved",
                    "page_text": "Workspace settings",
                    "why": "Invoices can only be sent from your verified domain, acme-invoices.com. Even one wrong letter means the email provider rejects every invoice.",
                    "mistakes": [
                        {"pattern": r"acme-?invoice\.com", "say": "I think there's a small typo: it says acme-invoice dot com. It needs an s: acme-invoices dot com."},
                        {"pattern": r"acme-invoices\.co(?!m)", "say": "Almost! The address ends in dot co. It should end in dot com."},
                        {"pattern": r"acme-invoicess", "say": "There's an extra s in invoices. It should be acme-invoices dot com."},
                        {"pattern": r"acmeinvoices\.com", "say": "I think the dash is missing. It should be acme, dash, invoices dot com."},
                    ],
                },
                {
                    "title": "Test delivery",
                    "instruction": "Tell the customer: wait, I'll test it. Then run the send_test_invoice test.",
                    "simpler_hint": "",
                    "where": "",
                    "target_text": "",
                    "success_text": "",
                    "test_id": "send_test_invoice",
                    "why": "I'm sending a real test invoice from your account, to prove emails go out again.",
                    "mistakes": [],
                },
            ],
            "done_message": "So, to recap: the sender address had a typo, acme-invoces instead of acme-invoices, so every invoice was rejected. You fixed it, and the test invoice just went out. Your invoices will be delivered again. You can resend the two failed invoices from the Invoices page.",
        },
        {
            "_id": "invoiceflow-setup",
            "pack_id": "invoiceflow",
            "type": "setup",
            "title": "First-time setup: send your first invoice",
            "keywords": "setup start new first invoice getting started onboarding",
            "account_id": "newco",
            "steps": [
                {
                    "title": "Set your sender email",
                    "instruction": "Click Settings in the left menu, then the Email tab. In Sender email type billing@newco.io and press Save changes.",
                    "simpler_hint": "Settings is the last item in the left menu. Then click the Email tab at the top. Type billing@newco.io in the Sender email box and click the blue Save changes button.",
                    "where": "Settings, then the Email tab",
                    "target_text": "Settings",
                    "success_text": "Settings saved",
                    "why": "Every invoice is sent from this address, so it has to use your verified domain, newco.io.",
                    "mistakes": [
                        {"pattern": r"newco\.com", "say": "Careful: your verified domain is newco dot io, not newco dot com."},
                        {"pattern": r"billing@newco(?!\.)", "say": "The address isn't finished yet: it should be billing@newco.io."},
                    ],
                },
                {
                    "title": "Add your first customer",
                    "instruction": "Click Customers in the left menu, then Add customer. Enter a name and an email, then press Save customer.",
                    "simpler_hint": "Customers is the second item in the left menu. The Add customer button is at the top right.",
                    "where": "Customers page, top right button",
                    "target_text": "Add customer",
                    "success_text": "Customer saved",
                    "page_text": "Customers",
                    "why": "An invoice always goes to a customer, so we need at least one saved first.",
                    "mistakes": [],
                },
                {
                    "title": "Create and send your first invoice",
                    "instruction": "Click Invoices in the left menu, then New invoice. Pick the customer, enter an amount, and press Create and send.",
                    "simpler_hint": "Invoices is the third item in the left menu. The New invoice button is at the top right.",
                    "where": "Invoices page, top right button",
                    "target_text": "New invoice",
                    "success_text": "Invoice sent",
                    "page_text": "Invoices",
                    "test_id": "first_invoice_sent",
                    "why": "This is the real thing: the invoice goes out by email to your customer.",
                    "mistakes": [],
                },
            ],
            "done_message": "You're all set. Your sender address is on your verified domain, your first customer is saved, and your first invoice is on its way. Next time, it's just New invoice and Create and send.",
        },
        {
            "_id": "invoiceflow-tour-recurring",
            "pack_id": "invoiceflow",
            "type": "tour",
            "title": "New feature tour: Recurring invoices",
            "keywords": "new feature recurring automatic schedule repeat tour what's new",
            "account_id": "acme",
            "steps": [
                {
                    "title": "Meet Recurring",
                    "instruction": "We just released Recurring invoices. Click Recurring in the left menu, the one marked New.",
                    "simpler_hint": "In the left menu, find the item with a small New badge. Click it.",
                    "where": "left menu, item with the New badge",
                    "target_text": "Recurring",
                    "success_text": "Recurring invoices",
                    "why": "It sends the same invoice for you on a schedule, so you never forget to bill a regular customer.",
                    "mistakes": [],
                },
                {
                    "title": "Start a schedule",
                    "instruction": "Click New schedule. Recurring sends the same invoice automatically every week or month.",
                    "simpler_hint": "The New schedule button is at the top right of the page.",
                    "where": "top right of the Recurring page",
                    "target_text": "New schedule",
                    "success_text": "Repeat every",
                    "page_text": "Recurring invoices",
                    "why": "A schedule is one customer, one amount, and how often to send it.",
                    "mistakes": [],
                },
                {
                    "title": "Create your first schedule",
                    "instruction": "Pick a customer, enter the amount, choose Repeat every month, and press Create schedule.",
                    "simpler_hint": "Fill the three boxes from top to bottom, then click the blue Create schedule button.",
                    "where": "the form on the Recurring page",
                    "target_text": "Create schedule",
                    "success_text": "Schedule created",
                    "page_text": "Recurring invoices",
                    "why": "From now on the invoice goes out by itself every cycle.",
                    "test_id": "recurring_created",
                    "mistakes": [],
                },
            ],
            "done_message": "That's Recurring invoices: set it once, and regular customers get billed on time without you lifting a finger. Any questions about it?",
        },
    ],
}

# Product demo (a category of its own: guide type "demo"), for a client or a new joiner. Rujal: "the AI agent will
# guide me through that screen and teach what this is, with an example at each step, and solve my doubts; fast: what
# the feature is, how to set it up step by step, and answers in between if I ask". Read from the live Agora Console on
# 2026-11-20 (/telephony/campaigns, /telephony/campaigns/create, a campaign's View Results): exact labels and defaults.
# Each step starts with "explain" (what it is + a real example, said once) and then ONE action ("short" / the action's
# "say", which is all that's repeated). The next step comes the moment the screen shows it's done. Nothing is saved or
# launched: the walk ends at Download template, before Schedule campaign.
DEMO_OUTBOUND = {
    "_id": "agora-demo-outbound-campaigns",
    "pack_id": "agora-console",
    "type": "demo",
    "title": "Demo: Outbound Campaigns",
    "keywords": "demo onboarding walkthrough tour outbound campaign campaigns call a list contacts csv bulk calling "
                "reminders new joiner client",
    "minutes": 4,
    # Said to the AI (prompt.py): what a demo must never lead to on a real account.
    "avoid": "click Schedule campaign or Create Campaign (that starts calling real people), or Save as draft unless "
             "they ask for it. If they want to launch, tell them to upload their real contact list first.",
    # Said in the greeting (language.greeting): who it is, what they'll see, and that questions are welcome.
    "intro": "I'm your Agora guide for this demo. In about four minutes we'll set up an Outbound Campaign together: "
             "your AI agent phoning a whole list of people for you. Ask me anything, any time.",
    # Everything the AI may need to answer questions in between (prompt.py: WHAT YOU KNOW ABOUT THIS FEATURE).
    "knowledge": (
        "Outbound Campaigns (left menu, under Launch; console.agora.io/telephony/campaigns) lets a published Agent "
        "Studio agent phone a list of people by itself: delivery or appointment reminders, payment follow-ups, lead "
        "qualification, surveys, feedback calls. "
        "THE LIST: search, Advanced Filter, Create Outbound Campaign (top right); columns Campaign Name, Agent, Phone "
        "Number, Task Progress (calls done of total, like 1 / 1), Status (like Completed), Scheduled Time, Actions "
        "(View Results, Duplicate as draft, Delete). View Results shows Total calls, Total answered, Not answered, "
        "Voicemail, Failed, Transferred success and Transferred failed, a call status chart, Total duration, Success "
        "rate, and every call (time, call ID, from, to, status, duration, outcome), with Download Results, Duplicate as "
        "draft and Redial as New Campaign (calls the ones who didn't answer again). "
        "BEFORE A CAMPAIGN you need: a published agent (the Agents list says Live; an unpublished one isn't offered: "
        "'No deployed agent option is available yet', with a Create Agent link), a phone number imported in Phone "
        "Numbers (through a SIP trunk, like Twilio Elastic SIP Trunking; it's the caller ID people see), and a CSV of "
        "contacts. "
        "CREATE NEW CAMPAIGN is one page. Top right: Save as draft, and Schedule campaign (it says Create Campaign when "
        "Launch immediately is on). Campaign Details: Campaign name (required, only for your team), AI agent (required, "
        "the published agent that talks), Phone number (required, the caller ID). Launch Timing: Launch immediately "
        "(on: calls start the moment it's created). Off: Timezone, Scheduled start time, and Call windows (days, like "
        "Weekdays, with Start and End times, 09:00 AM to 06:00 PM by default; Add day, Add time range), so nobody is "
        "called at night. Call delay ms (1500 by default: one new call every 1.5 seconds, about 0.7 calls a second) and "
        "Concurrency limit (15 by default: calls running at the same time). Call Settings: Max call seconds (300: the "
        "longest a call may last), Ring seconds (30: how long it rings before giving up), Silence seconds (120); "
        "switches Store transcripts and Store call recording (both on by default), Voicemail detection (hang up on "
        "answering machines), End-of-conversation hangup, Silence hangup, Fax detection hangup. Transfer to Human: a "
        "switch; Transfer type Phone number or SIP; Transfer destination (your team's number or SIP address); Transfer "
        "criteria (when the agent hands over; Show Example fills in a sample: the caller asks for a person, needs access "
        "the agent doesn't have, or the issue is complex or sensitive, and the agent tries to solve it first). Call "
        "Analysis: Post Call Data Extraction switch; Data points: Call Outcome (Boolean, built in: did the call "
        "succeed) and Custom evaluations (Add evaluation: Name, Type Boolean, Text or Number, Description), like "
        "confirmed_delivery as Boolean or callback_time as Text. Contacts List (right side): Recipients CSV, required to "
        "create or schedule, optional for a draft; the first column must be phone_number with the country code "
        "(+919876543210); other columns become variables the agent can use, like {{name}} in its prompt or greeting; "
        "UTF-8, up to 25 MB and 50,000 rows; Download template gives the format. "
        "Leaving the form with changes asks 'Save campaign draft?': Cancel, Leave without saving, Save as draft. "
        "Call only people who agreed to be called, in their local calling hours, and honour do-not-call requests (in "
        "India the DND registry, in the US TCPA rules)."),
    "steps": [
        {"title": "Open Outbound Campaigns", "app": "agora",
         "explain": "Outbound Campaigns is where your AI agent phones a whole list of people for you, like reminding "
                    "customers about tomorrow's delivery.",
         "actions": [{"app": "agora"},
                     {"click": "Outbound Campaigns", "say": "Click Outbound Campaigns on the left, under Launch.",
                      "done_url": "/telephony/campaigns"}],
         "url_done": "/telephony/campaigns",
         "short": "Click Outbound Campaigns on the left, under Launch.",
         "instruction": "Click Outbound Campaigns in the left menu, under Launch.",
         "simpler_hint": "In the left menu, under the word Launch.",
         "where": "left menu, under Launch",
         "why": "Every campaign lives there: who it calls, how far it got, and the results.",
         "target_text": "Outbound Campaigns", "mistakes": []},
        {"title": "Start a campaign", "app": "agora",
         "explain": "This list shows every campaign: which agent calls, from which number, how far it got, and its "
                    "status. Let's make one.",
         "actions": [{"click": "Create Outbound Campaign", "say": "Click Create Outbound Campaign, top right.",
                      "done_url": "/campaigns/create"}],
         "url_done": "/campaigns/create",
         "short": "Click Create Outbound Campaign, top right.",
         "instruction": "Click Create Outbound Campaign at the top right of the list.",
         "simpler_hint": "The white button with a plus, top right.",
         "where": "top right of the Outbound Campaigns page",
         "why": "The whole setup is one form: who calls, from which number, when, the call rules, and who gets called.",
         "target_text": "Create Outbound Campaign", "ok_clicks": "Advanced Filter", "mistakes": []},
        {"title": "Name it", "app": "agora",
         "explain": "The whole setup is this one page. Campaign name is just for your team, like Diwali offer "
                    "reminders.",
         "actions": [{"type": "Campaign name=", "say": "Type a name in Campaign name."}],
         "short": "Type a name in Campaign name.",
         "instruction": "Type a name for the campaign in Campaign name, at the top of Campaign Details.",
         "simpler_hint": "The first box on the left, under Campaign Details.",
         "where": "Campaign Details, top left",
         "why": "Only your team sees it, in the campaign list and the results.",
         "target_text": "Campaign name", "mistakes": []},
        # The two dropdowns: picking in them isn't reported as a click (the extension skips comboboxes and options),
        # so the screen says when it's done: the placeholder is gone.
        {"title": "Choose the agent", "app": "agora",
         "explain": "AI agent is the voice bot that talks on every call. Only published agents show up here.",
         "short": "Choose one in the AI agent box.",
         "instruction": "Open the AI agent box and choose the agent that will talk on the calls.",
         "simpler_hint": "The box under Campaign name that says Select deployed agent. Click it, then click an agent.",
         "where": "Campaign Details, under Campaign name",
         "why": "Its prompt, voice and language are what every person on your list hears.",
         "target_text": "Select deployed agent|AI agent", "done_when_gone": "Select deployed agent",
         "page_text": "Campaign Details", "mistakes": []},
        {"title": "Choose the caller ID", "app": "agora",
         "explain": "Phone number is the caller ID people see. It comes from Phone Numbers, through your SIP trunk.",
         "short": "Choose one in the Phone number box.",
         "instruction": "Open the Phone number box and choose the number the calls come from.",
         "simpler_hint": "The small box under AI agent that says Select phone number.",
         "where": "Campaign Details, under AI agent",
         "why": "People see this number when their phone rings, and can call it back.",
         "target_text": "Select phone number|Phone number", "done_when_gone": "Select phone number",
         "page_text": "Campaign Details", "mistakes": []},
        {"title": "When calls start", "app": "agora",
         "explain": "Launch Timing is when calls start. Off, you pick a start time and call windows, like weekdays 9 to "
                    "6. On, it dials the moment you create it.",
         "short": "Turn on Launch immediately.",
         "instruction": "Turn on the Launch immediately switch in Launch Timing.",
         "simpler_hint": "The switch on the right of Launch immediately, under Launch Timing.",
         "where": "Launch Timing, below Campaign Details",
         "why": "Scheduling keeps calls inside polite hours; launching at once suits urgent reminders.",
         "target_text": "Launch immediately", "success_text": "Create Campaign", "mistakes": []},
        {"title": "A human backup", "app": "agora",
         "explain": "See, the schedule is gone, and the top button says Create Campaign now. Below, Call Settings caps "
                    "each call, like 300 seconds. Next, Transfer to Human hands the call to your team, like when a "
                    "caller asks for a manager.",
         "short": "Turn on Transfer to human.",
         "instruction": "Scroll down to Transfer to Human and turn on the Transfer to human switch.",
         "simpler_hint": "Below Call Settings, the switch on the right of Transfer to human.",
         "where": "Transfer to Human, below Call Settings",
         "why": "The agent handles the easy calls, and your team gets the ones that need a person.",
         "target_text": "Transfer to human", "success_text": "Transfer destination", "mistakes": []},
        {"title": "When to hand over", "app": "agora",
         "explain": "Transfer destination is your team's number or SIP address. Transfer criteria tells the agent when "
                    "to hand over.",
         "actions": [{"click": "Show Example", "say": "Click Show Example to see some rules."}],
         "short": "Click Show Example to see some rules.",
         "instruction": "Click Show Example, above the Transfer criteria box.",
         "simpler_hint": "On the right, just above the big Transfer criteria box.",
         "where": "Transfer to Human, above Transfer criteria",
         "why": "Clear rules stop the agent from handing over too early or too late.",
         "target_text": "Show Example", "mistakes": []},
        {"title": "Results from every call", "app": "agora",
         "explain": "That's a ready-made rule: hand over when the caller asks for a person, or it's too complex. Next, "
                    "Call Analysis pulls answers out of every call, like did they confirm, yes or no.",
         "short": "Turn on Post Call Data Extraction.",
         "instruction": "Turn on the Post Call Data Extraction switch in Call Analysis.",
         "simpler_hint": "At the bottom of the form, the switch on the right of Post Call Data Extraction.",
         "where": "Call Analysis, at the bottom of the form",
         "why": "You get answers as data, ready for a sheet or your CRM, instead of listening to every recording.",
         "target_text": "Post Call Data Extraction", "success_text": "Data points", "mistakes": []},
        {"title": "Who gets called", "app": "agora",
         "explain": "Call Outcome is built in, and Add evaluation adds your own questions. Last, Contacts List on the "
                    "right: a CSV of who to call, first column phone_number. Extra columns, like name, let the agent "
                    "greet each person by name.",
         "actions": [{"click": "Download template", "say": "Click Download template."}],
         "short": "Click Download template.",
         "instruction": "Click Download template in Contacts List, on the right.",
         "simpler_hint": "At the top of the Contacts List box, on the right side of the page.",
         "where": "Contacts List, right side",
         "why": "The template has the right columns, so the upload works the first time.",
         "target_text": "Download template", "mistakes": []},
    ],
    "done_message": "That's the whole setup! Upload your contact list, and the button at the top right starts the "
                    "calls. Afterwards, open the campaign from the list to see who answered. Any questions?",
}

# Real products: screen-only guidance (no API, no tests). Steps are deliberately general because
# real consoles change; the AI reads the live screen (OCR + vision) to find the exact buttons.
AGORA_CONSOLE = {
    "pack": {
        "_id": "agora-console",
        "name": "Agora Console",
        "description": "Agora Console, Agent Studio and SIP trunk setup for Conversational AI (console.agora.io).",
        "logo_url": "",
        "product_url": "https://console.agora.io",
        # Not screen-only: for the customer's own voice bot (Agent Studio + Murf) there are real checks (Murf's voice
        # catalog) and a real test (the published bot joins the call). See app/agora/connector.py.
        "screen_only": False,
        "default_account_id": "pizzaco",
        # The apps (browser tabs) this pack's guides move between. Steps say which one they're in ("app"), and the AI
        # says at once when the customer is on the wrong tab or arrives on the right one (session/apps.py). Markers:
        # words only that app shows (used when there's no extension to give the tab's address).
        "apps": [
            {"id": "agora", "name": "Agora Console", "url": "console.agora.io",
             "markers": ["Agent Studio", "My Agents", "RTC Services", "Outbound Campaigns", "Re-Publish Agent",
                         "Unpublished changes", "Configure your ASR, LLM and TTS models", "ASR params JSON",
                         "TTS params JSON", "Refine the preview voice", "Control transcription model", "Model Credentials",
                         "Phone Numbers", "Agent Analytics", "Ready to Connect", "Start Call"]},
            {"id": "murf", "name": "Murf", "url": "murf.ai",
             "markers": ["Voice Library", "Streaming Voices", "Studio-quality Voices", "Copy Voice Parameters",
                         "Generate API Key", "Listen to your custom text", "All Age Groups", "All Genders",
                         "Featured Voices", "Voice Cloning", "Voice Changer"]},
        ],
        "tests": ["bot_speaks_hindi"],
        "experts": [{"topic": "agora setup sip trunk voice bot murf", "name": "Rujal", "channel": "slack", "handle": ""}],
        "human": {"name": "Rujal", "email": "", "slack_id": "", "phone": ""},
        "jira_assignee_email": "",
        "github_repo": "",
        "docs": [],
        # Always in the (cached) system prompt: where things are + what usually goes wrong.
        # Source: Agora docs read 2026-11-18 (introduction/console-setup, introduction/projects, ai/studio,
        # ai/studio/deploy/sip-trunk, import, inbound, ai/studio/build/test-agent, conversational-ai status codes).
        "context": """WHERE THINGS ARE IN AGORA CONSOLE
- Sign-in page: "Enter email", "Enter password", "Sign in" button, "Google", "GitHub", "Sign up", "Forgot password?".
- Sidebar (project pages): "Home", "RTC Services", "Webhooks", "Agora Analytics". Sidebar (account pages): "Usage", "Projects", "Billing".
  Switch project with the "Project" dropdown at the top of the page.
- Username at the bottom of the sidebar opens: "Profile", "Subscriptions", "Extensions", "RESTful API Keys", "Settings",
  "Get Support", "Theme", "Back to classic console", "Sign out". The bell icon is notifications.
- Home: project card with "Manage credentials" -> "Project credentials" panel: "App ID" (copy icon), "Primary certificate"
  (copy), "Secondary certificate" ("Enable Secondary"), "Project ID" (this is NOT the App ID), "Generate Temp Token", .env download.
- Projects page: search, "Create project", and an "Actions" menu per project that opens "Credentials".
- RTC Services: an on/off toggle per product. Under "Intelligence": "Conversational AI Engine", "Real-Time Speech-to-Text".
- RESTful API Keys: "Create API Key" gives "Customer ID" and "Customer Secret" (secret downloadable only once; max 10 keys).
- Webhooks: "New Webhook" -> "Product", "Signing secret", "Region", "Receiving URL", "Subscribe to events", "IP whitelist", "Run health check", "Save".
- Settings tabs: "Account", "Teams and Members" ("Invite Member", "Create Role"), "SSO Management", "Notification Preferences".
- Agent Studio (Conversational AI workspace) areas: "Concierge", "Build", "Deploy", "Insights". Agents: select agent -> "Action" menu
  -> "Edit Agent"; editor tabs "Prompt", "Models", "Advanced", "Actions"; right panel "Test" tab with "Start Call"
  ("Ready to Connect" -> "Connecting" -> "Connected") and "Hang Up". Insights: "Agent analytics", "Call History".
- Phone Numbers -> "Add Phone Number": "Phone Number" (E.164, like +1234567890), "Vendor" = "SIP Trunk", "Display Name",
  "SIP Trunk Address", "Transport Protocol", "SIP Trunk Username", "SIP Trunk Password". After import, an Origination URI is shown.
  Inbound: "Associated Agent" column -> "Associate Agent" -> "Inbound Settings" -> "Assign to Agent" -> "Save changes".
- Twilio (Elastic SIP Trunk): "Elastic SIP Trunking" -> "Manage" -> "Trunks" -> "Create a new SIP Trunk". "General Settings" ->
  "Secure Trunking" (on = TLS, off = TCP or UDP). Outbound: "Termination" -> "Termination SIP URI"; "Authentication" ->
  "IP Access Control Lists" (all Agora SIP IPs) and optional "Credential Lists". Inbound: "Origination" -> "Add new Origination URI"
  (Priority 10, Weight 10). Number: "Phone Numbers" -> "Manage" -> "Active Numbers" -> configure with "SIP Trunk" -> save.
COMMON MISTAKES TO LOOK FOR ON THE SCREEN (say exactly what's wrong and where)
- Transport Protocol doesn't match Twilio Secure Trunking (TLS vs TCP/UDP): calls connect but there's no audio. TLS URIs use port 5061, TCP/UDP use 5060.
- Origination URI missing in Twilio, or different from the one Agora showed after import: inbound calls never reach the agent.
- IP Access Control List missing some Agora SIP IPs: outbound calls are rejected. "403 Forbidden" in trunk logs = Credential List or IP ACL wrong.
- Phone number not in E.164 format (needs + and country code).
- Number imported but no agent associated, or the agent not published.
- Copying the "Project ID" instead of the "App ID".
- "Conversational AI Engine" toggle off, or error "ServiceNotEnabled": the agent can't start.
- Calls drop after about 30 seconds: SIP session timer; check the trunk's timeout settings.
HINDI (AND OTHER INDIAN-LANGUAGE) VOICE BOTS: AGENT STUDIO + MURF. Checked on the live console and Murf's API, Nov 2026.
- The Models tab has three rows: ASR (the bot's ears, e.g. "Deepgram - nova-3"), LLM (its brain), TTS (its voice, e.g.
  "Murf - FALCON", with "Voice" next to it). The sliders icon at the end of a row opens its settings panel on the right,
  with a params JSON at the bottom. For a Hindi bot every part must be set for Hindi, and each one fails differently:
  - Ears: ASR "Language" English (US) (JSON "language": "en") -> Hindi speech is transcribed as English-sounding
    gibberish, so the bot answers the wrong thing. Fix: ASR panel -> Language -> Hindi (India) (JSON "language": "hi").
  - Voice: en-US-matthew (Agora's default "Matthew") only speaks American English -> Hindi replies come out in an
    American accent. Murf shows NO error for this. Fix: a FALCON voice that speaks Hindi (en-IN-samar or en-IN-pooja:
    Hindi, Hinglish and Indian English) AND "Locale" hi-IN (hi-LATN if the bot writes Hinglish in English letters).
    "Voice" and "Locale" are separate free-text fields in the TTS panel; nothing checks that they match.
  - Murf's Voice Library has two look-alike tabs: "Streaming Voices FALCON" and "Studio-quality Voices Gen2". Agora
    streams from FALCON; about 50 Gen2 voices aren't on FALCON (Murf: 400 "not supported for the selected model"), so
    the bot goes silent. Always pick from the FALCON tab. A voice can even speak different languages per model
    (en-IN-aarav: FALCON Hindi + English, Gen2 English only). Murf hides the voice ID behind a copy icon next to "Voice
    ID"; "Copy Voice Parameters" copies the voice and its locale.
  - Turn-taking: Agora's semantic end-of-speech supports English and Chinese only; other languages fall back to VAD. If
    Hindi callers get cut off: Advanced -> Turn Detection on -> Patient.
- Changes reach callers only after "Re-Publish Agent" (top right) and "Re-Publish Agent" again in the dialog ("Publish
  Agent" the first time); an "Unpublished changes" badge shows until then, and a toast "Agent published successfully!".
- Murf is BYOK in Agent Studio: your own Murf API key, saved as a credential.
- Tools: check_murf_voice (Murf's real voice catalog); play_voice_sample only when they ask to hear a voice.
For full details (IP lists, error codes) use search_docs.
ANY QUESTION ABOUT AGORA OR MURF (a judge or customer asks how they connect, how something works, what a page, button,
setting, price, limit or error means, or for a demo): call search_docs first and answer only from what it returns, in
your own short words. The knowledge base was read from the live Agora Console and Murf dashboards and tested on Murf's
API (Nov 2026). If it isn't there, say you'd check rather than guess; never invent a button, price, limit or code.""",
    },
    "docs": [
        ("Hindi voice bots on Agora Agent Studio with Murf FALCON voices", """
A Hindi voice bot needs Hindi ears, a Hindi voice and a Hindi locale. On the Models tab: ASR Language must be Hindi (India) (params JSON "language": "hi"); with English (US) the bot hears Hindi as English-sounding gibberish and answers the wrong thing.
TTS Murf: the Voice must be a Murf FALCON voice that speaks Hindi, for example en-IN-samar or en-IN-pooja (both speak Hindi, Hinglish and Indian English), and Locale must be hi-IN, or hi-LATN for Hinglish written in English letters. en-US-matthew (Agora's default Matthew) only speaks American English: Murf gives no error, it reads Hindi in an American accent.
Murf's Voice Library has Streaming Voices (FALCON) and Studio-quality Voices (Gen2). Agora streams from FALCON. About 50 Gen2 voices don't exist on FALCON; using one makes Murf return 400 (voice not supported for the selected model) and the bot goes silent. The same voice can speak different languages on each model.
Agora's semantic end-of-speech works for English and Chinese only; other languages fall back to VAD. If Hindi callers get cut off, open Advanced, turn on Turn Detection and choose Patient.
Changes only reach callers after Re-Publish Agent, then Re-Publish Agent again in the dialog.
"""),
        ("Outbound Campaigns: your agent calls a list of people", """
Outbound Campaigns (left menu) lets a deployed agent call a list of contacts by itself: sales outreach, follow-ups,
appointment reminders, surveys. (Source: docs.agora.io/en/ai/studio/deploy/campaign.)
Needed: a deployed (published) agent, an imported phone number to call from (its caller ID; for Twilio set up the SIP
trunk first), and a CSV contact list. The agent and the number can also be created from the campaign screen.
Set up (live console, Nov 2026): Outbound Campaigns > Create Outbound Campaign opens Create New Campaign, one page.
Campaign Details: Campaign name, AI agent (only published agents; "No deployed agent option is available yet" means
publish one first) and Phone number (the caller ID) are required. Launch Timing: Launch immediately, or Timezone,
Scheduled start time and Call windows (Weekdays 09:00 AM to 06:00 PM by default); Call delay ms (1500) and Concurrency
limit (15). Call Settings: Max call seconds (300), Ring seconds (30), Silence seconds (120), Store transcripts and Store
call recording (on), Voicemail detection, End-of-conversation hangup, Silence hangup, Fax detection hangup. Transfer to
Human: Transfer type (Phone number or SIP), Transfer destination, Transfer criteria (Show Example fills a sample). Call
Analysis: Post Call Data Extraction, with Call Outcome (Boolean, built in) and custom evaluations (Boolean, Text or
Number). Contacts List: Recipients CSV (required to create or schedule, optional for a draft; Download template gives
the format). The first column must be phone_number in E.164 format (+919876543210); other columns (name,
appointment_time, preferred_language...) become variables like {{name}} in the agent's prompt and greeting. At most
25 MB and 50,000 rows. Then Schedule campaign (Create Campaign when Launch immediately is on), or Save as draft. The
Outbound Campaigns list shows each campaign's agent, number, Task Progress (1 / 1) and Status; its Actions menu has
View Results, Duplicate as draft and Delete. View Results: Total calls, answered, Not answered, Voicemail, Failed,
Transferred, Success rate, every call, Download Results and Redial as New Campaign.
Only call people who agreed to it (in the US, TCPA: written consent for marketing calls, call 8 AM to 9 PM their time,
say who's calling, honour do-not-call requests).
"""),
        ("Agora Console: projects, App ID and certificate", """
Sign in at console.agora.io (the sign-in page is on sso2.agora.io): Enter email, Enter password, Sign in; or Google / GitHub. New users click Sign up.

Home shows the selected project's card. Click Manage credentials to open the Project credentials panel: App ID (copy icon), Primary certificate (copy icon), Secondary certificate (Enable Secondary, Disable Secondary, Delete Secondary, Make Primary), Project ID (not the App ID), Status (Disable project), Generate Temp Token, and a .env file download. Switch projects with the Project dropdown at the top.

Projects (sidebar): search, Create project (some docs say Create New), and an Actions menu per project that opens Credentials. When creating: Project Name, use case, App ID + Token (Recommended), then Create Project (or Submit). New projects have Conversational AI with Signaling (RTM) enabled by default.
"""),
        ("Agora Console: RTC Services, Conversational AI Engine, REST keys, webhooks", """
RTC Services (sidebar) lists products with an on/off toggle and a settings icon each, grouped as Intelligence (Conversational AI Engine, Real-Time Speech-to-Text), Media, Messaging and Signaling, Collaboration, Infrastructure. If Conversational AI Engine is off, agents can't start (API reason ServiceNotEnabled).

RESTful API Keys: click your username at the bottom of the sidebar, then RESTful API Keys, then Create API Key. Each key has a Customer ID and a Customer Secret; the secret can be downloaded only once. Maximum 10 keys. Not needed if you use token authentication.

Webhooks (sidebar): New Webhook, then Product, Signing secret, Region, Receiving URL, Subscribe to events, IP whitelist, Run health check, Save.

Usage: Total Usage (RTC minutes, agent minutes, Signaling messages) and Detailed Usage (View Breakdown). Billing: Account Balance, Reserved Balance, Your Invoices, Transactions, Payment Methods, Billing Information.
"""),
        ("Agent Studio: build, test, deploy", """
Agent Studio is the visual workspace in Agora Console for conversational AI voice agents. Areas: Concierge, Build, Deploy, Insights.
Build: Integrations (credentials, knowledge bases, MCP servers, Custom Tools, connectors). Edit an agent from Agents: select the agent, open the Action menu, choose Edit Agent. Editor tabs: Prompt, Models, Advanced, Actions. Models should use an Agora Managed Key or your own valid credentials.
Test: the Test tab in the right panel. Click Start Call; status goes Ready to Connect, Connecting, Connected. Hang Up ends the call. Publishing is a separate step.
Deploy: SIP trunk, import a phone number, inbound routing, publish, campaigns (outbound). Insights: Agent analytics, Call History.
"""),
        ("Agent test troubleshooting (Agora docs)", """
If you cannot connect to the agent: make sure the selected Agora project has Conversational AI enabled; check your internet connection; refresh the page and try again; if it persists, verify that all provider API keys are valid.
If the agent doesn't respond after you speak: check the microphone is enabled and the browser has permission; check the selected models use an Agora Managed Key or valid credentials; make sure your API keys are active and have quota.
If the agent misunderstands speech: reduce background noise; check the ASR language matches your language; adjust ASR settings or try another ASR provider.
If responses are irrelevant: refine the system prompt in the LLM configuration; check the LLM model; check the greeting message sets context.
If the voice sounds distorted: check the audio output device; try another TTS voice; adjust TTS parameters such as sample rate; try another TTS provider.
Debugging: the agent error event (110 agent error) has errors[].module (for example llm, tts, sip), errors[].code (vendor code) and errors[].message. Event 102 agent left gives the reason (for example idle timeout or connection failure).
"""),
        ("Conversational AI API status codes (Agora docs)", """
200 OK. 400 invalid request parameters: check the detail field. 401 authentication failed: a token must start with 007 and be generated with your App ID and App Certificate; for Basic auth check the Authorization header (Customer ID and Customer Secret). 403 unauthorized: resolve account or billing issues, or ask support to activate the service. 404 agent not found or already exited. 409 agent conflict: an agent with the same name exists; use a different name. 422 access limit exceeded: ask support to raise your quota. 429 rate limit: retry with backoff. 500/502 server or gateway error: contact support if it persists. 503 agent startup failure and 504 timeout: retry with backoff.
Reasons: ServiceNotEnabled (service not enabled for this project: turn on Conversational AI Engine in RTC Services), AccountSuspended, InvalidPermission (service not activated), InvalidRequestBody (not valid JSON), MissingRequiredField, InvalidFieldValue, ResourceQuotaLimitExceeded / ConcurrencyLimitExceeded (too many concurrent agents), ServiceUnavailable, ResourceAllocationFailed, TaskConflict (same agent name already running), TaskNotFound (agent didn't start, was aborted, or is gone).
"""),
        ("SIP trunk setup: Twilio Elastic SIP Trunk + Agora (Agora docs)", """
Prerequisites: an active SIP trunk account, a phone number that supports SIP Trunking, a deployed/published agent, and Conversational AI enabled.
Twilio: 1) Phone Numbers > Manage > Active Numbers: check the number is active and supports SIP Trunking (or Buy a number). 2) Elastic SIP Trunking > Manage > Trunks > Create a new SIP Trunk. 3) Configure the number to use the trunk (Voice Configuration > Configure with > SIP Trunk, choose the trunk, Save configuration). 4) SIP Trunk > General Settings > Secure Trunking: enabled means TLS, disabled means TCP or UDP. 5) Outbound: Termination > Termination SIP URI (for example yourcompany.pstn.twilio.com). 6) Outbound: Elastic SIP Trunking > Manage > IP Access Control Lists > Create new Access Control List, add all Agora IPs, then Termination > Authentication > IP Access Control Lists, select it, Save. Optional Credential Lists (username and password). 7) Inbound: Origination > Add new Origination URI, Priority 10, Weight 10, Add.
Agora: Phone Numbers > Add Phone Number: Phone Number in E.164 (+1234567890), Vendor SIP Trunk, Display Name, SIP Trunk Address (your Termination SIP URI), Transport Protocol (TLS if Secure Trunking is on, else TCP or UDP), SIP Trunk Username and Password (leave blank if you use no credential list), then Add Phone Number. For inbound, copy the Origination URI shown after import into Twilio, then Associated Agent > Associate Agent > Inbound Settings > Assign to Agent, set Hang-up Configuration (Max Call Duration, Silence Timeout), Save changes.
"""),
        ("SIP trunk: Origination URIs and Agora IPs by region (Agora docs)", """
Origination URIs (inbound, Agora to your trunk). US (+1): TLS sip:sbc-us-west-1.viblinx.com:5061, TCP/UDP sip:sbc-us-west-1.viblinx.com:5060. Americas, Europe, Oceania, Brazil (+52 +54 +55 +56 +51 +44 +33 +49 +39 +34 +61 +64): TLS sip:sbc-sa-east-1.viblinx.com:5061, TCP/UDP sip:sbc-sa-east-1.viblinx.com:5060. APAC, India, Africa (+82 +65 +81 +91 +886 +27 +20 +254): TLS sip:sbc-ap-south.viblinx.com:5061, TCP/UDP sip:sbc-ap-south.viblinx.com:5060.
Agora outgoing IPs for the IP Access Control List (outbound). +1: 49.51.250.59, 49.51.250.76. +52 +54 +55 +56 +51 +44 +33 +49 +39 +34 +61 +64: 43.157.157.7, 43.157.180.46, 43.157.154.150, 43.157.147.39, 43.157.160.149, 43.157.170.160, 43.157.176.50, 43.157.182.24, 43.157.150.207, 43.157.146.198, 43.157.186.243, 43.157.149.172. +82 +65 +81 +91 +886 +27 +20 +254: 3.111.249.176, 15.207.132.164, 13.205.109.117, 13.127.230.35, 13.200.127.200, 13.205.242.117, 13.232.246.98, 13.235.159.216, 43.204.61.200, 52.66.173.52, 65.1.195.82, 65.1.38.21.
"""),
        ("SIP trunk troubleshooting (Agora docs)", """
Inbound calls don't reach the agent: the Origination URI is missing or wrong; make the trunk's Origination URI match the one Agora shows after import.
Outbound calls rejected by the SIP trunk: the IP Access Control List is missing or incomplete; add all Agora SIP IPs to the trunk's ACL.
Calls connect but no audio: TLS vs TCP/UDP mismatch; make Secure Trunking and Transport Protocol match.
One-way audio: firewall or NAT; whitelist the Agora IPs on both sides.
403 Forbidden in the trunk logs: authentication failed; check the Credential List or IP ACL.
Call drops after about 30 seconds: SIP session timer; check the trunk timeout settings.
"""),
    ],
    "guides": [
        {
            "_id": "agora-console-setup",
            "pack_id": "agora-console",
            "type": "setup",
            "title": "Get your App ID and turn on Conversational AI",
            "keywords": "agora app id certificate project conversational ai enable setup console credentials",
            "steps": [
                {"title": "Sign in", "instruction": "Sign in with your email and password, or with Google or GitHub.",
                 "simpler_hint": "Type your email in the Enter email box, your password below it, then click Sign in.",
                 "where": "middle of the sign-in page", "target_text": "Enter email|Sign in", "success_text": "Manage credentials", "mistakes": []},
                {"title": "Open your project's credentials", "instruction": "On Home, click Manage credentials on your project card.",
                 "simpler_hint": "Make sure the right project is picked in the Project dropdown at the top, then click Manage credentials on the card.",
                 "where": "project card on Home", "target_text": "Manage credentials", "success_text": "Primary certificate", "mistakes": []},
                {"title": "Copy the App ID", "instruction": "Click the copy icon next to App ID. Careful: Project ID is a different number.",
                 "simpler_hint": "In the Project credentials panel, find the line that says App ID, not Project ID, and click the small copy icon beside it.",
                 "where": "Project credentials panel", "target_text": "App ID", "success_text": "", "mistakes": []},
                {"title": "Copy the Primary certificate", "instruction": "Click the copy icon next to Primary certificate, and keep it secret.",
                 "simpler_hint": "It's in the same panel, labelled Primary certificate.",
                 "where": "Project credentials panel", "target_text": "Primary certificate", "success_text": "", "mistakes": []},
                {"title": "Check Conversational AI is on", "instruction": "Click RTC Services in the sidebar and make sure Conversational AI Engine is switched on.",
                 "simpler_hint": "In the left menu click RTC Services. Under Intelligence, Conversational AI Engine has an on-off switch.",
                 "where": "RTC Services, Intelligence section", "target_text": "RTC Services|Conversational AI Engine", "success_text": "", "mistakes": []},
            ],
            "done_message": "You have your App ID and certificate, and Conversational AI is on.",
        },
        {
            "_id": "agora-sip-setup",
            "pack_id": "agora-console",
            "type": "setup",
            "title": "Set up a SIP trunk (Twilio) for your Agora agent",
            "keywords": "sip trunk twilio phone number elastic import inbound outbound setup telephony call",
            "steps": [
                {"title": "Create the trunk in Twilio", "instruction": "In the Twilio Console open Elastic SIP Trunking, then Trunks, and click Create a new SIP Trunk.",
                 "simpler_hint": "In Twilio's left menu: Elastic SIP Trunking, then Manage, then Trunks.", "where": "Twilio left menu",
                 "target_text": "Create a new SIP Trunk|Trunks|Elastic SIP Trunking", "success_text": "", "mistakes": []},
                {"title": "Choose secure trunking", "instruction": "In the trunk's General Settings, note Secure Trunking: on means TLS, off means TCP or UDP. We'll need this later.",
                 "simpler_hint": "Open General Settings on your trunk and look at the Secure Trunking switch.", "where": "trunk General Settings",
                 "target_text": "Secure Trunking", "success_text": "", "mistakes": []},
                {"title": "Point your number at the trunk", "instruction": "Open Phone Numbers, Active Numbers, pick your number, configure it with SIP Trunk and your trunk, then save.",
                 "simpler_hint": "Phone Numbers, Manage, Active Numbers. Click your number, set Configure with to SIP Trunk.", "where": "Twilio Phone Numbers",
                 "target_text": "Active Numbers|Configure with", "success_text": "", "mistakes": []},
                {"title": "Import the number into Agora", "instruction": "In Agora, open Phone Numbers and click Add Phone Number. Use + and the country code, Vendor SIP Trunk, and a Transport Protocol that matches Secure Trunking.",
                 "simpler_hint": "TLS if Secure Trunking is on, TCP or UDP if it's off. The SIP Trunk Address is your Termination SIP URI.", "where": "Agora Phone Numbers",
                 "target_text": "Add Phone Number|Phone Numbers", "success_text": "", "mistakes": []},
                {"title": "Inbound: add the Origination URI in Twilio", "instruction": "Copy the Origination URI Agora shows, then in Twilio open Origination and click Add new Origination URI. Priority 10, Weight 10.",
                 "simpler_hint": "It must be exactly the URI Agora showed, including the port: 5061 for TLS, 5060 for TCP or UDP.", "where": "trunk Origination page",
                 "target_text": "Add new Origination URI|Origination", "success_text": "", "mistakes": []},
                {"title": "Outbound: allow Agora's IPs", "instruction": "In Twilio, set the Termination SIP URI, then under Authentication add an IP Access Control List with all of Agora's SIP IPs for your region.",
                 "simpler_hint": "Missing even one IP can make outbound calls fail. I can read the list for your region.", "where": "trunk Termination page",
                 "target_text": "IP Access Control Lists|Termination", "success_text": "", "mistakes": []},
                {"title": "Connect the number to your agent", "instruction": "Back in Agora Phone Numbers, click Associate Agent on your number, choose the agent in Inbound Settings, and Save changes.",
                 "simpler_hint": "Look in the Associated Agent column for Associate Agent.", "where": "Agora Phone Numbers list",
                 "target_text": "Associate Agent|Assign to Agent", "success_text": "", "mistakes": []},
            ],
            "done_message": "Your SIP trunk is connected. Try calling the number to test it.",
        },
        {
            "_id": "agora-sip-fix-inbound",
            "pack_id": "agora-console",
            "type": "fix",
            "title": "Inbound calls don't reach my agent",
            "keywords": "inbound call not reaching agent ring nothing sip trunk origination not working phone",
            "steps": [
                {"title": "Check the number is connected to the agent", "instruction": "Open Phone Numbers in Agora and check your number has an agent in the Associated Agent column, and that the agent is published.",
                 "simpler_hint": "If it says Associate Agent, no agent is connected yet: click it and pick your agent.", "where": "Agora Phone Numbers list",
                 "target_text": "Associated Agent|Associate Agent|Phone Numbers", "success_text": "", "mistakes": []},
                {"title": "Compare the Origination URI", "instruction": "In Twilio, open your trunk's Origination page and compare the URI with the one Agora showed. It must match exactly, including the port.",
                 "simpler_hint": "Port 5061 is for TLS, 5060 for TCP or UDP. A wrong region or port means calls never arrive.", "where": "trunk Origination page",
                 "target_text": "Origination", "success_text": "", "mistakes": []},
                {"title": "Check the number uses the trunk", "instruction": "In Twilio Active Numbers, open your number and check it's configured with SIP Trunk and the right trunk.",
                 "simpler_hint": "Configure with should say SIP Trunk.", "where": "Twilio Active Numbers",
                 "target_text": "Configure with|Active Numbers", "success_text": "", "mistakes": []},
            ],
            "done_message": "That should fix it. Try calling your number again.",
        },
        {
            "_id": "agora-sip-fix-audio",
            "pack_id": "agora-console",
            "type": "fix",
            "title": "Calls connect but there's no audio (or one-way audio)",
            "keywords": "no audio silent one way audio call connects but cannot hear sip tls tcp udp transport",
            "steps": [
                {"title": "Check Secure Trunking in Twilio", "instruction": "In Twilio, open the trunk's General Settings and tell me if Secure Trunking is on or off.",
                 "simpler_hint": "On means TLS, off means TCP or UDP.", "where": "trunk General Settings",
                 "target_text": "Secure Trunking", "success_text": "", "mistakes": []},
                {"title": "Match the Transport Protocol in Agora", "instruction": "In Agora Phone Numbers, edit your number and make Transport Protocol match: TLS if Secure Trunking is on, TCP or UDP if it's off.",
                 "simpler_hint": "Open the Action menu on your number, choose Edit, change Transport Protocol, then Save.", "where": "Agora Phone Numbers",
                 "target_text": "Transport Protocol|Edit", "success_text": "", "mistakes": []},
                {"title": "One-way audio: check the firewall", "instruction": "If you hear only one side, allow Agora's SIP IPs through your firewall or NAT on both sides.",
                 "simpler_hint": "I can read you the IP list for your region.", "where": "", "target_text": "", "success_text": "", "mistakes": []},
            ],
            "done_message": "Audio should work now. Make a test call.",
        },
        {
            "_id": "agora-sip-fix-outbound",
            "pack_id": "agora-console",
            "type": "fix",
            "title": "Outbound calls are rejected (403 Forbidden)",
            "keywords": "outbound call rejected failed 403 forbidden campaign sip termination acl credential",
            "steps": [
                {"title": "Check the IP Access Control List", "instruction": "In Twilio, open the trunk's Termination page, then Authentication, and check an IP Access Control List with all of Agora's SIP IPs is selected.",
                 "simpler_hint": "If no list is selected, or IPs are missing, outbound calls are rejected.", "where": "trunk Termination page",
                 "target_text": "IP Access Control Lists|Termination", "success_text": "", "mistakes": []},
                {"title": "Check credentials", "instruction": "If you use a Credential List, make sure the same username and password are in Agora's SIP Trunk Username and Password.",
                 "simpler_hint": "A 403 Forbidden in the trunk logs usually means these don't match.", "where": "trunk Authentication",
                 "target_text": "Credential Lists", "success_text": "", "mistakes": []},
                {"title": "Check the Termination SIP URI", "instruction": "Make sure Agora's SIP Trunk Address is your trunk's Termination SIP URI.",
                 "simpler_hint": "It looks like yourcompany.pstn.twilio.com.", "where": "trunk Termination page",
                 "target_text": "Termination SIP URI", "success_text": "", "mistakes": []},
            ],
            "done_message": "Outbound calls should go through now. Try one.",
        },
        {
            "_id": "agora-agent-fix-connect",
            "pack_id": "agora-console",
            "type": "fix",
            "title": "My agent won't connect or doesn't respond",
            "keywords": "agent not connecting won't connect start call test no response not responding error servicenotenabled",
            "steps": [
                {"title": "Check Conversational AI is on", "instruction": "Click RTC Services and check Conversational AI Engine is switched on for this project.",
                 "simpler_hint": "Make sure the right project is picked in the Project dropdown first.", "where": "RTC Services, Intelligence",
                 "target_text": "Conversational AI Engine|RTC Services", "success_text": "", "mistakes": []},
                {"title": "Check the model keys", "instruction": "Edit your agent and open the Models tab. Each model should use an Agora Managed Key or a valid key of your own.",
                 "simpler_hint": "Agents, then the Action menu, then Edit Agent, then the Models tab.", "where": "agent editor",
                 "target_text": "Models|Edit Agent", "success_text": "", "mistakes": []},
                {"title": "Test again", "instruction": "Open the Test tab and click Start Call. It should go from Ready to Connect, to Connecting, to Connected.",
                 "simpler_hint": "Allow the microphone if the browser asks.", "where": "right panel of the agent editor",
                 "target_text": "Start Call|Test", "success_text": "Connected", "mistakes": []},
            ],
            "done_message": "Your agent is connecting now.",
        },
        {
            # The Agora + Murf demo: a Hindi voice bot ("PizzaCo Hindi Bot", a real Agent Studio agent) with English
            # ears and an American Murf voice. The AI knows this problem and its fix from the start (intro), guides
            # the two fixes across Agora Console and Murf (each step says its app/tab), then checks it for real.
            "_id": "agora-murf-hindi-fix",
            "pack_id": "agora-console",
            "type": "fix",
            "title": "My Hindi voice bot sounds American and doesn't understand customers",
            "account_id": "pizzaco",
            # Said in the greeting: short. "knowledge" is the full picture for the AI's prompt.
            "intro": "I know this one: your bot has English ears and an American voice. We'll fix both.",
            "knowledge": "When a Hindi voice bot sounds American and doesn't understand Hindi, two settings are almost "
                         "always wrong: its ears (the ASR language) are English, and its Murf voice only speaks "
                         "American English. Fix both in Agora's Agent Studio and Murf's voice library, publish, check. "
                         "PizzaCo Hindi Bot is in the project 'Default Project'. Agents belong to a project: if the "
                         "Agents list is empty ('No agents found') or doesn't show the bot, they're in another project; "
                         "the project name is at the top, next to 'Project' (click it, choose Default Project). Never "
                         "guess another place for the bot.",
            "keywords": "hindi hinglish indian language voice bot agent accent american sounds wrong robotic doesn't "
                        "understand misunderstands wrong answers murf voice locale asr deepgram language pizzaco",
            "steps": [
                # "actions": one action at a time (session/walk.py, Rujal 8e9b1b94): said one by one, each the moment
                # the last one is done; skipped when their page already shows it (done_url in the address).
                {"title": "Open the bot's Models tab", "app": "agora",
                 "actions": [{"app": "agora"},
                             {"click": "Agents|My Agents", "say": "Click Agents in the left menu.", "done_url": "/agents"},
                             {"click": "PizzaCo Hindi Bot", "say": "Click PizzaCo Hindi Bot.", "done_url": "/agents/",
                              # Not in the list: almost always another project is selected (seen live, 3f247acc).
                              "if_missing": {"on_url": "console.agora.io/agents", "pick": "Default Project",
                                             "point": "Project",
                                             "say": "I don't see PizzaCo Hindi Bot here, so you're probably in "
                                                    "another project. Click the project name at the top, next to "
                                                    "Project.",
                                             "pick_say": "Choose Default Project."}},
                             {"click": "Models", "say": "Click the Models tab at the top.", "done_url": "tab=models"}],
                 "short": "Open PizzaCo Hindi Bot, then the Models tab.",
                 "url_done": "tab=models",
                 "ok_clicks": "Agents|PizzaCo Hindi Bot|Models|My Agents|Open Agent Studio|Agent Studio",
                 # Walked click by click (a first-timer hasn't seen Agent Studio): said right after each click.
                 "next_after": [["Open Agent Studio|Agent Studio", "Now click Agents on the left."],
                                ["Agents|My Agents", "Now click PizzaCo Hindi Bot."],
                                ["PizzaCo Hindi Bot", "Now click the Models tab at the top."]],
                 "instruction": "Open PizzaCo Hindi Bot from Agents, then click the Models tab at the top.",
                 "simpler_hint": "Agents in the left menu, click PizzaCo Hindi Bot, then Models, next to Prompt.",
                 "where": "Agents in the left sidebar, then the tabs above the editor",
                 "why": "That's where the bot's ears, brain and voice are set: speech recognition, the LLM, and the Murf voice.",
                 "target_text": "Models|PizzaCo Hindi Bot", "success_text": "Configure your ASR, LLM and TTS models|ASR params JSON|TTS params JSON|Murf - FALCON",
                 "mistakes": []},
                {"title": "Fix the ears: speech recognition in Hindi", "app": "agora",
                 "actions": [{"app": "agora"},
                             {"click": "Models", "say": "Click the Models tab at the top.", "done_url": "tab=models"},
                             {"click": "Open ASR settings|Deepgram - nova-3",
                              "say": "Click the sliders icon on the ASR row, the Deepgram one."},
                             {"type": "Language=Hindi", "say": "Now set Language to Hindi (India)."}],
                 "short": "Click the sliders on the ASR row, set Language to Hindi.",
                 "already": "Ears are already Hindi.", "url": "tab=models", "url_hint": "Click the Models tab.",
                 "ok_clicks": "Open ASR settings|Deepgram - nova-3|Models|Close",
                 "next_after": [["Open ASR settings|Deepgram - nova-3", "Now set Language to Hindi (India)."]],
                 # The sliders icon has no text, only its label: what people call it -> that label (for pointing).
                 "also_called": [["slider|sliders|settings icon|filter icon", "Open ASR settings"]],
                 "instruction": "Click the sliders icon at the right end of the ASR row, the Deepgram one, and change "
                                "Language from English (US) to Hindi (India).",
                 "simpler_hint": "The little sliders icon on the Deepgram row, then the Language dropdown in the panel.",
                 "where": "the ASR row on the Models tab, then the panel on the right",
                 "why": "Right now your bot listens for English, so a Hindi sentence turns into English-sounding "
                        "gibberish and it answers the wrong thing.",
                 "target_text": "Open ASR settings|Deepgram - nova-3", "check": "asr_hindi", "mistakes": []},
                {"title": "Find a Hindi voice on Murf FALCON", "app": "murf",
                 "actions": [{"app": "murf"},
                             {"click": "Voice Library", "say": "Click Voice Library on the left."},
                             {"click": "Streaming Voices|FALCON", "say": "Click Streaming Voices, FALCON, at the top."},
                             {"click": "English - US & Canada|English - US|Language",
                              "say": "Click the language dropdown, the one that says English."},
                             {"type": "*=Hindi", "say": "Type Hindi."},
                             {"pick": "Hindi - India", "say": "Pick Hindi - India in the list."}],
                 "short": "Open Voice Library, FALCON tab, filter Hindi.",
                 "skip_if": "tts_hindi_voice", "already": "The voice is already Hindi.",
                 "ok_clicks": "Voice Library|Streaming Voices",
                 "next_after": [["Voice Library", "Now open the language dropdown and type Hindi."]],
                 "instruction": "Open the Voice Library, stay on Streaming Voices, FALCON, and set the language filter to Hindi.",
                 "simpler_hint": "Voice Library in Murf's left menu, the FALCON tab at the top left, then the language "
                                 "dropdown, type Hindi.",
                 "where": "Murf's API dashboard, Voice Library",
                 "why": "Agora streams speech from Murf FALCON, so only FALCON voices work in a live call. The Gen2 tab "
                        "looks the same, but many of those voices aren't on FALCON and your bot would go silent.",
                 "target_text": "Voice Library|Streaming Voices", "check": "murf_hindi_falcon",
                 "mistakes": [{"pattern": "Audiobooks|Documentary|E-?learning|Explainers",
                               "say": "Careful, that's the Studio-quality Gen2 tab. Agora streams from Murf FALCON, and "
                                      "many Gen2 voices aren't on FALCON, so your bot would go silent. Click Streaming "
                                      "Voices, FALCON, at the top left."}]},
                {"title": "Put the Hindi voice and locale in Agora", "app": "agora",
                 "actions": [{"app": "agora"},
                             {"click": "Models", "say": "Click the Models tab at the top.", "done_url": "tab=models"},
                             {"click": "Open TTS settings|Murf - FALCON", "say": "Click the sliders icon on the Murf row."},
                             {"type": "Voice=en-IN-samar", "say": "In the Voice box, type en-IN-samar."},
                             {"type": "Locale=hi-IN", "say": "Now in the Locale box, type hi-IN."}],
                 "short": "On the Murf row, set Voice en-IN-samar and Locale hi-IN.",
                 "already": "The voice is already Hindi.", "url": "tab=models", "url_hint": "Click the Models tab.",
                 "ok_clicks": "Open TTS settings|Murf - FALCON|Models|Close",
                 "next_after": [["Open TTS settings|Murf - FALCON", "Now set Voice to en-IN-samar and Locale to hi-IN."]],
                 "also_called": [["slider|sliders|settings icon|filter icon", "Open TTS settings"]],
                 "instruction": "Samar and Pooja speak Hindi and Hinglish. Open the sliders icon on the Murf row and set "
                                "Voice to en-IN-samar and Locale to hi-IN.",
                 "simpler_hint": "Voice is the box under Model; Locale is two boxes below it. Type en-IN-samar and hi-IN.",
                 "where": "the TTS row on the Models tab, then the panel on the right",
                 "why": "The voice picks the speaker and the locale picks the language. Murf won't complain if they "
                        "don't match, it just reads Hindi in the wrong accent, so both have to be right.",
                 "target_text": "Open TTS settings|Murf - FALCON", "check": "tts_hindi_voice", "mistakes": []},
                {"title": "Publish the fix", "app": "agora",
                 "actions": [{"click": "Close", "say": "Close this panel with the X at the top right.",
                              "while_seen": "Refine the preview voice|Murf only supports BYOK"},   # (done: no panel)
                             {"click": "Re-Publish Agent|Publish Agent", "say": "Click Re-Publish Agent at the top right."},
                             {"click": "Re-Publish Agent|Publish Agent|Publish|Confirm",
                              "say": "Click Re-Publish Agent again, in the box that opened."}],
                 "short": "Click Re-Publish Agent, top right, then confirm.",
                 "ok_clicks": "Re-Publish Agent|Publish Agent|Close",
                 "instruction": "Close the panel and click Re-Publish Agent at the top right, then Re-Publish Agent "
                                "again in the box that opens.",
                 "simpler_hint": "Re-Publish Agent is next to the LIVE badge at the top right.",
                 "where": "top right of the agent editor",
                 "why": "Callers get the published version. Until you publish, they still hear the old American voice.",
                 "target_text": "Re-Publish Agent", "check": "published", "mistakes": []},
                {"title": "Check the published bot",
                 "short": "Checking it now.",
                 "instruction": "Nothing to click: I'm checking your published bot.",
                 "where": "",
                 "why": "I'm starting your published bot on Agora in a private test channel and checking its voice with "
                        "Murf, so we know callers get the fix.",
                 "target_text": "", "test_id": "bot_speaks_hindi", "mistakes": []},
            ],
            "done_message": "Try it: Test panel, Start Call.",
        },
        DEMO_OUTBOUND,
    ],
}


MURF = {
    "pack": {
        "_id": "murf",
        "name": "Murf AI",
        "description": "Murf AI text-to-speech (Falcon voices).",
        "logo_url": "",
        "product_url": "https://murf.ai",
        "screen_only": True,
        "tests": [],
        "experts": [{"topic": "murf setup", "name": "Rujal", "channel": "slack", "handle": ""}],
        "human": {"name": "Rujal", "email": "", "slack_id": "", "phone": ""},
        "jira_assignee_email": "",
        "github_repo": "",
        "docs": [],
    },
    "docs": [
        ("Murf API keys and Falcon voices", """
Murf's API needs an API key, created in the API section of your Murf account. Copy it once and store it safely.
Falcon is Murf's low-latency streaming model for real-time voice agents. Pick a voice id (for example an English US voice) from the voice library.
In Agora Conversational AI, set the TTS vendor to murf, with your API key, the voiceId, and model FALCON.
"""),
    ],
    "guides": [
        {
            "_id": "murf-setup",
            "pack_id": "murf",
            "type": "setup",
            "title": "Get a Murf API key and pick a Falcon voice",
            "keywords": "murf api key voice falcon tts setup",
            "steps": [
                {"title": "Sign in to Murf", "instruction": "Open murf.ai and sign in.", "simpler_hint": "Type murf.ai in the address bar, then click Log in.", "where": "browser address bar", "target_text": "", "success_text": "", "mistakes": []},
                {"title": "Open the API section", "instruction": "Find the API section of your account.", "simpler_hint": "Look for API in the top menu or your account menu.", "where": "top menu or account menu", "target_text": "API", "success_text": "", "mistakes": []},
                {"title": "Create an API key", "instruction": "Create a new API key and copy it somewhere safe.", "simpler_hint": "Look for a button that says create or generate key.", "where": "API page", "target_text": "API Key", "success_text": "", "mistakes": []},
                {"title": "Pick a voice", "instruction": "Open the voice library and choose a voice that supports Falcon. Note its voice id.", "simpler_hint": "Look for Voices or Voice library.", "where": "API page or voice library", "target_text": "Voice", "success_text": "", "mistakes": []},
            ],
            "done_message": "You have your Murf API key and a voice id, ready for Agora.",
        }
    ],
}

# The Agora + Murf knowledge base (seed/kb/<folder>/*.md, see seed/knowledge.py). Demo calls run on the Agora pack,
# and judges ask about Murf there too, so it gets both folders.
AGORA_CONSOLE["kb"] = ["agora", "murf"]
MURF["kb"] = ["murf"]

ALL = [INVOICEFLOW, AGORA_CONSOLE, MURF]
