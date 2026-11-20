# Using Murf as the voice of an Agora Conversational AI agent

**Murf with Agora, how they fit together:** Murf is a supported text-to-speech vendor for Agora's Conversational AI Engine. Agora runs the real-time voice agent inside an Agora channel and handles low-latency audio transport plus ASR, LLM and TTS orchestration. Your backend starts the agent with Agora's REST join call and picks Murf in the tts block, so the agent speaks with Murf voices.

**Murf with Agora, the tts block:** In the join request, set tts.vendor to "murf" and pass params: api_key (Murf API key, required), base_url (wss://global.api.murf.ai/v1/speech/stream-input), voiceId, locale, rate, pitch, model and sample_rate. Murf's own page uses voiceId "Gordon", locale "en-US", rate 0, pitch 0, model "falcon-2.1" and sample_rate 24000.

**Murf with Agora, Agora's own example differs slightly:** Agora's Murf page (docs.agora.io/en/ai/models/tts/murf) uses voiceId "Matthew" and model "FALCON" with the same base_url and sample_rate 24000. Murf's docs say FALCON is an older name that now maps to Falcon 2.1, so both work. Agora's server SDKs expose the same settings as a MurfTTS class in Python, TypeScript and Go.

**Murf with Agora, which params are required:** Agora marks only api_key as required; base_url, voiceId, locale, rate, pitch, model and sample_rate are optional. Agora warns that any other params are passed straight through to Murf without validation, and points to Murf's WebSocket API reference for the full option list.

**Murf with Agora, it uses Murf's WebSocket:** The base_url is Murf's Falcon WebSocket endpoint (stream-input), so the Agora integration runs on Falcon 2.1 streaming. Gen2 cannot be used here, because Gen2 streaming was decommissioned in October 2026. A regional host such as wss://in.api.murf.ai/v1/speech/stream-input can replace global to pin the region.

**Murf with Agora, choosing a Hindi or Indian voice:** Use a Falcon 2.1 voice whose supportedLocales include the target locale, for example locale "hi-IN" or "hi-LATN" with a voice such as Samar, Anisha or Pooja, or "en-IN" for Indian English. Check with GET /v1/speech/voices?model=falcon-2.1. A Gen2-only voice or an unsupported locale makes Murf reject the voice (INVALID_VOICE, not supported for the selected model), and the agent stays silent.

**Murf with Agora, prerequisites:** Murf's integration page lists Conversational AI enabled on the Agora project; an Agora App ID, Customer ID and Customer secret (Basic auth for REST); an RTC token for the agent; API keys for an LLM such as OpenAI and for Murf; and a client app built with Agora's Voice or Video SDK. A successful join returns 200 OK with agent_id, create_ts and status.

**Murf with Agora, concurrency is the main limit:** Each Agora agent speaking through Murf holds an active Falcon context while it talks. On Free and Pay-as-you-go plans Murf allows 5 concurrent streams in US-East and 2 in every other region, and global.api.murf.ai routes to the nearest region (India traffic goes to ap-south-1, limit 2). Going over closes the Murf WebSocket with code 4029 and stops every context on it, so several agents speaking at once in India can go silent. Use us-east or ask Murf for a higher limit.

**Murf with Agora, maturity note:** Agora's Murf page says the integration is fully supported and has passed functional validation, but is newer to the platform, so more provider-specific edge cases may appear as usage grows.

**Murf with Agora, writing text for Falcon:** Murf's best practices apply when an LLM writes what the Agora agent says. Use short, fully punctuated sentences, no markdown, emoji or SSML, Hindi in Devanagari, digits and currency in written form (₹4,250), months as words, and codes with spaces or commas between characters. Falcon adds pauses from punctuation and has no SSML.

Sources: https://murf.ai/api/docs/integrations/agora , https://docs.agora.io/en/ai/models/tts/murf , https://murf.ai/api/docs/text-to-speech-models/falcon-2-1 , https://murf.ai/api/docs/resources/rate-limits , https://murf.ai/api/docs/text-to-speech/errors , https://murf.ai/api/docs/voices-styles/voice-library , https://murf.ai/api/docs/resources/best-practices , https://murf.ai/api/docs/changelog
