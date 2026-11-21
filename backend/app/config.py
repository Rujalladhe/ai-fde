import os
import time
from functools import lru_cache
from pathlib import Path

from dotenv import dotenv_values
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    agora_app_id: str = ""
    agora_app_certificate: str = ""
    agora_customer_id: str = ""
    agora_customer_secret: str = ""
    murf_api_key: str = ""
    murf_voice_id: str = "en-US-matthew"
    anthropic_api_key: str = ""
    claude_model: str = "claude-haiku-5-5"
    # Thinking before a spoken reply. Off: first words in ~0.66 s instead of ~2.1 s (measured 2026-11-19, Haiku 5.5,
    # effort low, our prompt). Replies are filtered sentence by sentence so no plan or step talk is ever spoken.
    claude_thinking: bool = False
    # No guide fits the customer's problem -> Claude thinks the whole fix through once, in the background, and the call
    # follows that plan like a guide (agents/plan.py).
    auto_plan: bool = True
    # Say a one-word acknowledgement ("Okay." / "जी।") the moment the customer's turn reaches us, while Claude writes the
    # answer, so they hear the AI react about a second sooner.
    instant_filler: bool = True
    # Claude Haiku 5.5 list price per million tokens (prompts up to 100K), for the impact dashboard's AI cost.
    claude_input_usd_per_mtok: float = 0.10
    claude_output_usd_per_mtok: float = 0.50   # lightweight + cheap; vision-capable
    # Interruptions. The meeting page turns the AI down the moment the customer starts talking (~150 ms) and Agora then
    # stops it (~0.8 s, measured). Agora's speaker lock (SAL) keeps other voices and room noise from interrupting or
    # being transcribed as the customer. A noise that still cuts the AI off -> it carries on (session/resume.py).
    # Agora Selective Attention Locking: ignores ~95% of background voices/noise. OFF by default: on a real laptop
    # (2026-11-19) Agora's VAD heard the customer but ARES returned EMPTY text for every turn while it was on (it had
    # locked onto another voice), so the AI couldn't hear the customer at all. VOICE_SPEAKER_LOCK=true to turn it on.
    voice_speaker_lock: bool = False
    vad_speech_threshold: float = 0.65          # 0-1, Agora default 0.5: higher = needs a clearer voice to count as speech
    interrupt_while_speaking_ms: int = 500      # Agora default 160. 500: a cough or a bump no longer cuts the AI off
    # Agora stops the AI on any sound on the customer's mic (its VAD), or not. Off (default): Agora never cuts the AI
    # mid-line; the meeting page's own voice detector (words, not a fan, a TV or typing) asks the server to stop it.
    # Measured 2026-11-20 with a talking fake customer: on, a 10.6 s line was cut at 2.8 s; off, a 12.5 s line played in
    # full and the interrupt API still stopped one at exactly 3.0 s. Call 295c52ef: lines played 0-3 s of 1-9 s.
    agora_cuts_on_sound: bool = False
    interrupt_ms: int = 300                     # same, while the AI is silent (start of the customer's turn)
    # Silence that ends the customer's turn in non-English languages (English uses Agora's semantic end-of-speech).
    # 500 (was 700, Agora's default is 640): the AI leads with yes/no questions, so answers are short; raise it if the
    # AI starts answering before people finish.
    end_of_speech_silence_ms: int = 500
    # Teach calls: the expert narrates while doing the task and pauses mid-sentence ("So the phone numbers that we'll
    # have... can you see my screen?"). Call 81181927: semantic end-of-speech (320 ms) answered every half-sentence
    # and the AI talked over them. Then 3 s of silence was too slow (call 21ed3827: the AI spoke 4-5 s after the expert
    # stopped). Rujal: "when the person stops for 2 seconds, then the AI should ask". So Agora's VAD ends the turn after
    # 1 s of silence, the server writes the reply meanwhile and holds it until 2 s; it says nothing if the expert has
    # started talking again (brain.respond). (Agora's VAD maximum is 2000 ms: 3000 was refused with a 400.)
    teach_end_of_speech_ms: int = 1000
    teach_reply_hold_s: float = 1.0
    # Customer calls: a line that stops mid-sentence ("Yeah. So", "Okay. I will click the": no full stop, or ending on
    # "so" / "the" / a comma) waits this long for more before the AI answers, and the AI says nothing if they go on
    # (Rujal, b1ec54af: "it should speak when the customer is quiet for 3-4 seconds, like a human does"). With Agora's
    # own end-of-speech wait that is ~3 s of quiet. A finished sentence ("." or "?") is still answered at once: in 267
    # English lines from past calls, 223 ended in "." or "?" and almost all of the 44 others were cut-off halves. 0 = off.
    reply_hold_s: float = 2.5
    # Agora join properties.geofence.area: GLOBAL | NORTH_AMERICA | EUROPE | ASIA | INDIA | JAPAN ("" = not sent).
    # Agora's per-turn "transport" was ~450 ms in our calls (median). Tested 2026-11-19 with INDIA: the join took 4.3 s
    # (1.6 s without) and Agora reported no TTS metrics for its lines, so it's off until heard on a real call.
    agora_geofence: str = ""
    # Murf speaking speed (-50..50, Agora passes it to Murf). A little slower and clearer for first-time users.
    murf_rate: int = -5
    # Draw every instruction on the real page (arrow, red circle, spotlight)? False (Rujal, 2026-11-20): conversational;
    # the pointer appears when the customer is confused, asks where, clicks wrong, looks around or gets stuck.
    pointer_always: bool = False
    # Short Murf clips ("Yes, that's it!") played by the meeting page itself, ~0.1 s after a right click, while the
    # next instruction is on its way through Agora (session/clips.py). Needs MURF_API_KEY. Off (Rujal, 2026-11-20,
    # call 8e9b1b94: "another AI voice comes in, it sounds different"): every word goes through the call's own voice,
    # the reaction and the next action as one line ("Nice. Click Models."), ~0.7 s later but never two voices.
    instant_clips: bool = False
    # Screen reading: "auto" = Apple Vision on macOS (fast, exact; build with scripts/build_macocr.sh) else RapidOCR;
    # "apple" or "rapid" to force one. ocr_languages: Apple Vision recognition languages, comma-separated.
    ocr_engine: str = "auto"
    ocr_languages: str = "en-US"
    # Meaning-based search of help docs and past cases (app/vectors.py): a local embedding model, no API key.
    # Off -> keyword search only. The model downloads once (~1.2 GB) into backend/.models.
    search_embeddings: bool = True
    embed_model: str = "google/embeddinggemma-300m"
    # The customer's own voice bot (demo: "PizzaCo Hindi Bot", an Agora Agent Studio agent). The final check starts its
    # PUBLISHED version in a private test channel (Agora join with pipeline_id); it never joins the meeting.
    customer_bot_pipeline_id: str = ""
    customer_bot_name: str = "PizzaCo Hindi Bot"
    customer_bot_listen_s: int = 25             # longest the bot stays in the call per visit (the customer can end it)
    mongo_url: str = "mongodb://localhost:27017"
    mongo_db: str = "implementai"
    public_base_url: str = ""
    frontend_base_url: str = "http://localhost:5173"
    jira_base_url: str = ""
    jira_email: str = ""
    jira_api_token: str = ""
    jira_project_key: str = ""
    jira_assignee_email: str = ""
    # Root-cause search (the investigator). Sentry: auth token (project:read, event:read) + org/project slugs;
    # SENTRY_DSN lets the demo product report its errors. Grafana: service-account token + the Loki datasource uid;
    # LOKI_PUSH_* lets the demo product send log lines (Grafana Cloud > Loki > Send logs).
    sentry_auth_token: str = ""
    sentry_org: str = ""
    sentry_project: str = ""
    sentry_api_url: str = "https://sentry.io"
    sentry_dsn: str = ""
    grafana_url: str = ""
    grafana_token: str = ""
    grafana_loki_uid: str = ""
    loki_push_url: str = ""
    loki_user: str = ""
    loki_token: str = ""
    slack_bot_token: str = ""
    slack_channel_id: str = ""
    github_token: str = ""
    github_repo: str = "Rujalladhe/implementai"
    gmail_address: str = ""
    gmail_app_password: str = ""
    teams_webhook_url: str = ""
    # Encrypts the tokens of the tools a workspace connects itself (integrations/connections.py). Empty: a key is made
    # once in .connections.key (next to .env, git-ignored).
    connections_key: str = ""
    # Phone escalation: the AGORA agent calls the specialist (Agora Platform API, telephony transport).
    # Twilio is only the SIP carrier; its keys are used by scripts/setup_phone.py to build the trunk.
    agora_phone_number_id: str = ""  # number_id of the number imported into Agora (written by setup_phone.py)
    escalation_phone: str = ""       # who to call if the pack's human has no phone (E.164, e.g. +9198...)
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    phone_llm_vendor: str = "anthropic"   # Agora's vendor name for Claude in the Platform API
    agora_platform_auth: str = "token"    # "token" (ConvoAI token) or "basic" (Customer ID/Secret)
    # How the AI reaches the specialist when it escalates: "app" (free: rings the On-call page over Agora),
    # "phone" (Agora phone call via SIP; needs a paid carrier), or "both".
    escalation_mode: str = "app"
    team_key: str = ""                 # required for anything reached through a public tunnel except /llm
    frontend_public_url: str = ""      # public HTTPS link to the app (for phones), set by scripts/tunnel_frontend.sh
    sip_username: str = ""
    sip_password: str = ""
    # The AI's face: a Protoface realtime avatar in the call, speaking the AI's words (agora/avatar.py). On when a key is
    # set (app.protoface.com > Developer > API keys). 6 credits a minute; Free plan sessions end after 2 minutes.
    protoface_api_key: str = ""
    protoface_avatar_id: str = "av_stock_001"
    protoface_api_url: str = "https://api.protoface.com"
    avatar_enabled: bool = True

    def integrations(self) -> dict[str, bool]:
        return {
            "agora": bool(self.agora_app_id and self.agora_app_certificate),
            "murf": bool(self.murf_api_key),
            "protoface": bool(self.protoface_api_key and self.avatar_enabled),
            "claude": bool(self.anthropic_api_key),
            "public_url": bool(self.public_base_url),
            "jira": bool(self.jira_base_url and self.jira_email and self.jira_api_token and self.jira_project_key),
            "slack": bool(self.slack_bot_token and self.slack_channel_id),
            "github": bool(self.github_token),
            "gmail": bool(self.gmail_address and self.gmail_app_password),
            "teams": bool(self.teams_webhook_url),
            "sentry": bool(self.sentry_auth_token and self.sentry_org and self.sentry_project),
            "grafana": bool(self.grafana_url and self.grafana_token and self.grafana_loki_uid),
            "phone": bool(self.agora_customer_id and self.agora_customer_secret and self.agora_phone_number_id
                          and self.public_base_url and self.murf_api_key),
        }


@lru_cache
def _settings() -> Settings:
    return Settings()


# A quick tunnel's address changes each time it starts, and the tunnel scripts start a new one by themselves when the
# old address is gone (scripts/tunnel_keep.sh). They write it to .env: read it again here, so new calls and links use
# it without restarting the backend.
_PUBLIC = (("PUBLIC_BASE_URL", "public_base_url"), ("FRONTEND_PUBLIC_URL", "frontend_public_url"))
ENV_CHECK_S = 2.0
_env = {"mtime": None, "checked": 0.0}


def _public_urls(s: Settings) -> None:
    now = time.monotonic()
    if now - _env["checked"] < ENV_CHECK_S:
        return
    _env["checked"] = now
    try:
        mtime = ENV_FILE.stat().st_mtime
    except OSError:
        return
    if mtime == _env["mtime"]:
        return
    first, _env["mtime"] = _env["mtime"] is None, mtime
    if first:
        return                          # Settings() has just read this same file
    values = dotenv_values(ENV_FILE)
    for key, attr in _PUBLIC:
        url = (values.get(key) or "").strip()
        if url and key not in os.environ and url != getattr(s, attr):
            setattr(s, attr, url)


def get_settings() -> Settings:
    s = _settings()
    _public_urls(s)
    return s
