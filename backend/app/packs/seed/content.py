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
        "tests": ["send_test_invoice", "first_invoice_sent", "recurring_created"],
        "experts": [
            {"topic": "email delivery", "name": "Rujal", "channel": "slack", "handle": ""},
            {"topic": "billing and payments", "name": "Rujal", "channel": "gmail", "handle": ""},
            {"topic": "anything else", "name": "Rujal", "channel": "teams", "handle": ""},
        ],
        "human": {"name": "Rujal", "email": "", "slack_id": ""},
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
                    "mistakes": [],
                },
                {
                    "title": "Open the Email tab",
                    "instruction": "At the top of the settings page, click the Email tab.",
                    "simpler_hint": "Under the title Workspace settings there are two tabs, General and Email. Click Email.",
                    "where": "the tabs under the page title",
                    "target_text": "Email",
                    "success_text": "Sender email",
                    "mistakes": [],
                },
                {
                    "title": "Fix the sender email",
                    "instruction": "Look at the Sender email box. It should be billing@acme-invoices.com. Correct it and press Save changes.",
                    "simpler_hint": "In the Sender email box, the word invoices is missing the letter i. Change it to billing@acme-invoices.com, then click the blue Save changes button.",
                    "where": "the Sender email box in the middle of the page",
                    "target_text": "Sender email",
                    "success_text": "Settings saved",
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
                    "mistakes": [],
                },
            ],
            "done_message": "Your invoices will be delivered again. You can resend the two failed invoices from the Invoices page.",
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
                    "mistakes": [],
                },
                {
                    "title": "Create and send your first invoice",
                    "instruction": "Click Invoices in the left menu, then New invoice. Pick the customer, enter an amount, and press Create and send.",
                    "simpler_hint": "Invoices is the third item in the left menu. The New invoice button is at the top right.",
                    "where": "Invoices page, top right button",
                    "target_text": "New invoice",
                    "success_text": "Invoice sent",
                    "test_id": "first_invoice_sent",
                    "mistakes": [],
                },
            ],
            "done_message": "You're all set: your first invoice is on its way.",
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
                    "mistakes": [],
                },
                {
                    "title": "Start a schedule",
                    "instruction": "Click New schedule. Recurring sends the same invoice automatically every week or month.",
                    "simpler_hint": "The New schedule button is at the top right of the page.",
                    "where": "top right of the Recurring page",
                    "target_text": "New schedule",
                    "success_text": "Repeat every",
                    "mistakes": [],
                },
                {
                    "title": "Create your first schedule",
                    "instruction": "Pick a customer, enter the amount, choose Repeat every month, and press Create schedule.",
                    "simpler_hint": "Fill the three boxes from top to bottom, then click the blue Create schedule button.",
                    "where": "the form on the Recurring page",
                    "target_text": "Create schedule",
                    "success_text": "Schedule created",
                    "test_id": "recurring_created",
                    "mistakes": [],
                },
            ],
            "done_message": "That's Recurring invoices. Any questions about it?",
        },
    ],
}

# Real products: screen-only guidance (no API, no tests). Steps are deliberately general because
# real consoles change; the AI reads the live screen (OCR + vision) to find the exact buttons.
AGORA_CONSOLE = {
    "pack": {
        "_id": "agora-console",
        "name": "Agora Console",
        "description": "Agora's developer console (console.agora.io).",
        "logo_url": "",
        "product_url": "https://console.agora.io",
        "screen_only": True,
        "tests": [],
        "experts": [{"topic": "agora setup", "name": "Rujal", "channel": "slack", "handle": ""}],
        "human": {"name": "Rujal", "email": "", "slack_id": ""},
        "jira_assignee_email": "",
        "github_repo": "",
        "docs": [],
    },
    "docs": [
        ("Agora projects, App ID and certificate", """
Every Agora app belongs to a project in the Agora Console. A project has an App ID (public) and an App Certificate (secret) used to create tokens.
Create a project from the Projects page. Choose the secured mode with App ID + Token for production apps.
The App ID is shown on the project list and the project's configuration page. The primary certificate is on the project's configuration page; keep it secret.
"""),
        ("Conversational AI Engine", """
Conversational AI Engine lets an AI agent join an Agora channel and talk with users by voice. It must be enabled for the project before agents can start.
The REST API needs your App ID and either a token or a Customer ID and Customer Secret (RESTful API credentials in the console).
Supported text-to-speech vendors include Murf (Falcon model).
"""),
    ],
    "guides": [
        {
            "_id": "agora-console-setup",
            "pack_id": "agora-console",
            "type": "setup",
            "title": "Get your App ID and turn on Conversational AI",
            "keywords": "agora app id certificate project conversational ai enable setup",
            "steps": [
                {"title": "Sign in", "instruction": "Open console.agora.io and sign in.", "simpler_hint": "Type console.agora.io in the address bar and sign in with your account.", "where": "browser address bar", "target_text": "", "success_text": "", "mistakes": []},
                {"title": "Open your project", "instruction": "Go to the Projects page and open your project, or create a new one.", "simpler_hint": "Look for Projects in the left menu.", "where": "left menu", "target_text": "Projects", "success_text": "", "mistakes": []},
                {"title": "Copy the App ID", "instruction": "Find the App ID of your project and copy it.", "simpler_hint": "The App ID is a long code of letters and numbers next to your project. There is a copy icon beside it.", "where": "project list or project page", "target_text": "App ID", "success_text": "", "mistakes": []},
                {"title": "Get the App Certificate", "instruction": "Open the project's configuration and copy the primary App Certificate. Keep it secret.", "simpler_hint": "Inside the project, look for App Certificate or Security.", "where": "project configuration page", "target_text": "Certificate", "success_text": "", "mistakes": []},
                {"title": "Enable Conversational AI", "instruction": "Find Conversational AI for this project and enable it.", "simpler_hint": "Look in the left menu or the project's features for Conversational AI.", "where": "left menu or project features", "target_text": "Conversational AI", "success_text": "", "mistakes": []},
            ],
            "done_message": "You have your App ID, your certificate, and Conversational AI is on.",
        }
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
        "human": {"name": "Rujal", "email": "", "slack_id": ""},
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

ALL = [INVOICEFLOW, AGORA_CONSOLE, MURF]
