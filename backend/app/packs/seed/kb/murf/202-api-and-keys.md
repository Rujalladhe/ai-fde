# Murf API keys, authentication and SDKs

**Murf API, getting an API key:** Create an API key in the Murf API Dashboard at https://murf.ai/api/dashboard. The help center says to save the key safely or download it as a TXT file, because it cannot be retrieved later. The docs suggest storing it in an environment variable named MURF_API_KEY.

**Murf API, how many keys per plan:** According to the help center, the Free Trial allows one API key at a time and Pay-as-you-go allows three keys at once. Enterprise customers get a custom number of keys, and for data residency Enterprise customers get region-specific keys from their account manager. Free and Pay-as-you-go users use the same key for every regional endpoint.

**Murf API, how to send the key:** HTTP requests send the key in a header named api-key (not Authorization: Bearer). For the TTS WebSocket, the docs' examples put it in the URL query as api-key=YOUR_KEY. Murf's best practices recommend sending the key in a header rather than the URL where the API accepts both, because URLs end up in proxy and server logs.

**Murf API, auth tokens for browsers:** GET https://api.murf.ai/v1/auth/token (with the api-key header) returns a short-lived token and its expiry time (expiryInEpochMillis). It lets client-side code call Text to Speech without exposing the API key; the token is sent in a header named token. Speech to Text does not accept auth tokens and must be called from a server.

**Murf API, key safety rules:** Murf says never ship the API key in a browser or mobile app, store keys in environment variables or a key manager, watch the usage dashboard for unexpected spikes, and revoke and rotate a key if it may have leaked.

**Murf API, base URLs:** Falcon 2.1 HTTP streaming is POST https://global.api.murf.ai/v1/speech/stream (or a regional host such as https://in.api.murf.ai/v1/speech/stream). Falcon WebSocket is wss://global.api.murf.ai/v1/speech/stream-input. Gen2 synthesis is POST https://api.murf.ai/v1/speech/generate. Listing voices is GET https://api.murf.ai/v1/speech/voices.

**Murf API, SDKs:** The docs list one official SDK, the Python SDK (pip install murf, GitHub murf-ai/murf-python-sdk), with Murf and MurfRegion classes, for example Murf(region=MurfRegion.IN). JavaScript examples in the docs use plain axios, fetch or the ws package; I did not find an official JavaScript SDK in the docs. There is also a cookbook at github.com/murf-ai/murf-cookbook and machine-readable OpenAPI and AsyncAPI specs.

**Murf API, usage tracking:** The FAQ says the dashboard shows daily and monthly usage, and Murf sends email alerts when usage nears plan limits.

Sources: https://murf.ai/api/docs/introduction/quickstart , https://murf.ai/api/docs/api-reference/authentication/generate-token , https://murf.ai/api/docs/resources/best-practices , https://murf.ai/api/docs/introduction/overview , https://murf.ai/api/docs/text-to-speech/data-residency , https://murf.ai/api/docs/resources/faq , https://help.murf.ai/generating-api-key
