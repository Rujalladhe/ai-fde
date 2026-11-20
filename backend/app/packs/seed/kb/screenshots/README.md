# Screenshots of the live Agora Console and Murf dashboards (20 Nov 2026)

Taken while building the knowledge base in agora/ and murf/ (the AI reads those .md files, not these images).

- `agora-01-home.jpg`: Agora Console Home: Conversational AI and RTC cards, Project details (App ID, Certificate), Account quotas (Conversational AI free minutes 252/300).
- `agora-02-agents-list.jpg`: Agents page: V3 Preview banner, Create Agent, agent list (PizzaCo Hindi Bot, ImplementAI Escalation, both Live).
- `agora-03-editor-prompt.jpg`: Agent editor, Prompt tab: system prompt, greeting, failure message; right panel Test / Code / Deploy with Start Call.
- `agora-04-editor-models.jpg`: Models tab, ASR-LLM-TTS mode: Deepgram nova-3, OpenAI gpt-4.1-mini, Murf FALCON (BYOK) voice en-IN-samar.
- `agora-05-asr-panel.jpg`: ASR settings panel: vendor deepgram, Agora Managed Key, Language Hindi (India), model nova-3, ASR params JSON.
- `agora-06-llm-panel.jpg`: LLM settings panel: vendor openai, model gpt-4.1-mini, temperature, top P, max history, modalities, JSON.
- `agora-07-tts-murf-panel.jpg`: TTS settings panel with Murf: 'Murf only supports BYOK' warning, credential, model FALCON, voice en-IN-samar, base URL, locale hi-IN, rate, pitch, sample rate.
- `agora-08-editor-more-menu.jpg`: Agent editor '...' menu: Delete agent; LIVE and 'Unpublished changes' badges; Re-Publish Agent.
- `agora-09-version-history.jpg`: Version history: deployments with LIVE / PREVIOUS DEPLOYMENT tags and notes.
- `agora-10-advanced-turn-detection.jpg`: Advanced tab: project card, Turn Detection presets (Responsive, Balanced, Patient, Custom), threshold, Start of Speech.
- `agora-11-advanced-speech-interruption.jpg`: Advanced tab: Start of Speech, End of Speech (semantic only English/Chinese), Interruption, Selective Attention Locking.
- `agora-12-advanced-more.jpg`: Advanced tab: Filler Words, Voice Format, Silent reminder, History (Max History), Opt out of data retention.
- `agora-13-actions-tab.jpg`: Actions tab: Knowledge Base, MCP server, Custom Tools (and Connectors).
- `agora-14-code-panel.jpg`: Code panel: Simple REST / Full REST curl to /join with pipeline_id.
- `agora-15-deploy-panel.png`: Deploy panel: Telephony deployment, Answer inbound calls, Make outbound calls.
- `agora-16-integrations-create-kb.jpg`: Integrations page, Create knowledge base: name, description, PDF/DOCX upload (10 files, 20 MB each).
- `agora-17-phone-numbers.jpg`: Phone Numbers: imported Twilio SIP number, display name, SIP trunk address, Associate Agent.
- `agora-18-add-phone-number.jpg`: Add Phone Number form: E.164 number, vendor SIP Trunk, display name, trunk address, TCP/UDP/TLS, username, password.
- `agora-19-edit-phone-inbound.jpg`: Edit phone number: inbound agent, transcript, recording, hangup, transfer to human, post-call analysis.
- `agora-20-campaigns-list.jpg`: Outbound Campaigns list: search, Advanced Filter, Create Outbound Campaign, two completed test campaigns.
- `agora-21-create-campaign.jpg`: Create New Campaign: campaign details, launch timing, contacts CSV; Save as draft / Schedule campaign.
- `agora-22-campaign-results.jpg`: Campaign results: totals (answered, not answered, voicemail, failed, transferred), distribution, Download Results, Redial.
- `agora-23-model-credentials.jpg`: Model Credentials: the 'Murf Falcon' TTS credential that holds the Murf API key.
- `agora-24-analytics-monitor.jpg`: Agent Analytics, Monitor: filters, total calls, duration, answered, call status distribution.
- `agora-25-session-error-events.jpg`: Session detail, Events: agent.joined, agent.left 'Idle for too long', model.error_occurred (ASR code 1000, vendor ares).
- `agora-26-session-latency.jpg`: Session detail, Latency: Total E2E 2329 ms, ASR TTFW 1000 ms, LLM TTFT 1873 ms, Murf TTS TTFA 192 ms; per-turn chart.
- `agora-27-rtc-services.jpg`: RTC Services: Conversational AI Engine, Real-Time STT, media services, signaling, collaboration, infrastructure.
- `agora-28-usage.jpg`: Usage: product picker, minutes by type, usage trend, notes.
- `agora-29-concierge.jpg`: Concierge panel: Agora's own AI assistant (create agent, diagnose, review calls, test).
- `agora-30-v3-preview.jpg`: V3 Agent Studio preview: Inbound / Outbound / API agent types; Secrets in sidebar.
- `murf-01-api-dashboard.jpg`: Murf API dashboard: products sidebar, API Keys, Usage, balance $7.85 free trial, Generate API Key.
- `murf-02-falcon-playground.jpg`: Murf FALCON 2.1 playground: Hindi text, Hindi - India, Namrita (F), Conversational, sample code for /v1/speech/stream.
- `murf-03-voice-picker.jpg`: Murf 'Streaming Voices FALCON 2' picker: filters, Hindi voices, Voice ID copy, Copy Voice Parameters.
