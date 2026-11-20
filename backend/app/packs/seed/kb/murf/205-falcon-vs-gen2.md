# Murf Falcon 2.1 versus Gen2

**Murf models, the one-line difference:** Falcon 2.1 is Murf's real-time streaming model for voice agents (about 100 ms to first audio, HTTP streaming and WebSocket). Gen2 is Murf's studio-quality, most customizable model for finished voiceover files, available only through the non-streaming Synthesize endpoint.

**Murf Gen2, streaming was decommissioned:** Murf announced in July 2026 that Gen2 streaming would be deprecated on 16 August 2026, and the changelog of 5 October 2026 says Gen2 has been decommissioned for the Streaming API. Gen2 remains available through POST /v1/speech/generate. So any real-time agent, including one on Agora, must use Falcon.

**Murf models, how to select them:** For streaming, send model "falcon-2.1"; if omitted, the streaming API defaults to falcon-2.1, and the older names falcon-2, falcon2 and FALCON are still accepted and use Falcon 2.1. For Gen2 on Synthesize, the docs say to pass modelVersion "GEN2" (Python SDK: model_version="GEN2").

**Murf models, feature comparison:** Both models support voices, multilingual locales, speed (rate) and pitch. Falcon 2.1 alone supports volume offset and inline IPA pronunciation; both support a pronunciation dictionary. Gen2 alone supports multiple styles, pause tags, audio duration and variations. Falcon 2.1 has only the Conversational style.

**Murf Gen2, studio controls:** Gen2 pause syntax is [pause <duration>] inside the text, for example [pause 1s], from 0.1 s to 5 s. audioDuration asks for a target length in seconds (rule of thumb: about 150 words or 1000 characters is about 60 seconds of audio). variation (0 to 5, default 1) adds natural changes in pause, pitch and speed. Gen2 outputs natively at 44.1 kHz and Murf says it was trained on 70,000+ hours of ethically sourced audio.

**Murf Falcon, no SSML:** Murf states Falcon has no spell or SSML tags. Pauses come from punctuation (a comma is a short beat, a full stop longer), codes are read character by character when you put spaces or commas between characters, and custom pause tags, audio duration and variations are not supported on the WebSocket.

**Murf models, speed, pitch and volume ranges:** rate and pitch take integers from -50 to 50, default 0, on both models. volumeOffset (Falcon only) is an integer from -50 to 50, default 0; values outside are clamped, not rejected. Murf suggests 10 to 25 for phone calls, 15 to 30 for mobile earpiece audio and 0 to 10 for desktop or browser WebRTC, and says it adds no latency.

**Murf models, pronunciation control:** On Falcon 2.1 you can write a word in IPA inside the text, wrapped in double quotes and slashes, for example Welcome to "/mɜːrf/". On both models you can send pronunciationDictionary, for example {"Murf": {"type": "IPA", "pronunciation": "mɜːrf"}} or type SAY_AS with replacement words. On the WebSocket it is pronunciation_dictionary inside voice_config.

**Murf models, pronunciation accuracy claim:** Murf claims 99.37% pronunciation accuracy, from an independent blind test across five languages described on the Gen2 page; the Falcon 2.1 page repeats the same 99.37% figure.

**Murf Falcon, scale and deployment claims:** Murf says Falcon 2.1 can support 10,000+ concurrent calls for enterprises, runs in 11 regional environments plus a global router, and can also be deployed on-premise or in your own AWS account via AWS Marketplace as a SageMaker endpoint (no Murf API key; text and audio stay in your account; AWS bills you).

**Murf models, price difference:** Murf's Falcon page says Falcon 2.1 costs 1 cent per 1,000 characters. The help center's pay-as-you-go page says Gen 2 costs $0.03 per 1,000 characters and Falcon $0.01 per 1,000 characters.

Sources: https://murf.ai/api/docs/text-to-speech-models/falcon-2-1 , https://murf.ai/api/docs/text-to-speech-models/gen-2 , https://murf.ai/api/docs/text-to-speech/speech-customization , https://murf.ai/api/docs/text-to-speech/synthesize , https://murf.ai/api/docs/text-to-speech/streaming , https://murf.ai/api/docs/resources/best-practices , https://murf.ai/api/docs/changelog , https://help.murf.ai/murf-api-pay-as-you-go
