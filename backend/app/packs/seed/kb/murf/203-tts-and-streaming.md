# Murf text-to-speech: HTTP streaming, WebSocket and Synthesize

**Murf API, three ways to make speech:** Murf has two TTS APIs. Streaming (Falcon 2.1) returns audio in real time, either over HTTP streaming when the full text is ready, or over a WebSocket when text arrives in pieces (for example LLM tokens). Synthesize (Gen 2) takes the full text and returns a file URL when generation finishes, for studio voiceovers.

**Murf Falcon, latency claim:** Murf states Falcon 2.1 has time-to-first-audio under 100 ms (also written as "about 100 ms"). Falcon 2.1's lower time to first spoken word was, per Murf, benchmarked independently by Coval. The earlier Falcon (Beta) launch in November 2025 claimed sub-130 ms. Murf says to measure time to first audio byte from a cloud server near the agent, not a laptop.

**Murf API, HTTP streaming request:** POST /v1/speech/stream with JSON fields text (required), voiceId (required), model (default falcon-2.1), locale, format (default WAV), sampleRate (default 24000), channelType (default MONO), rate, pitch, style (Falcon only supports Conversational), volumeOffset and pronunciationDictionary. The response body is raw audio bytes sent with chunked transfer encoding.

**Murf API, WebSocket streaming flow:** Connect to wss://global.api.murf.ai/v1/speech/stream-input?api-key=KEY&model=falcon-2.1&sample_rate=24000&format=PCM (or WAV). First send a voice_config frame (voice_id, locale, style, rate, pitch, volume_offset, pronunciation_dictionary) with a context_id, then text frames with the same context_id, and "end": true on the last text of the turn. Audio comes back as base64 chunks in "audio" frames, then a "final" frame.

**Murf API, WebSocket field rules:** All WebSocket fields are snake_case (voice_id, not voiceId). Sending text before voice_config makes Murf use a default voice and return a NO_VOICE_CONFIG warning. "end": true closes the turn, frees its concurrency slot and clears that context's voice_config, so you must resend voice_config before reusing the context_id. The WebSocket supports Falcon only.

**Murf API, interruptions (barge-in):** When the user talks over the agent, send a "clear" frame with that turn's context_id so Falcon stops sending queued audio. Do not put text in the same frame as clear; that text is dropped with the TEXT_IGNORED_WITH_CLEAR warning. Murf recommends one context_id per turn.

**Murf API, WebSocket timing and idle close:** A Murf TTS WebSocket closes automatically after 3 minutes of inactivity (normal close code 1000). You may keep up to 10 times your streaming concurrency limit in open WebSocket connections; open sockets do not use concurrency, only contexts that are generating audio do.

**Murf API, WAV header quirk:** With format=WAV, only the first audio chunk of each context carries a 44-byte WAV header with placeholder length fields. To avoid it, request format=PCM, which gives headerless little-endian 16-bit samples.

**Murf Falcon, predictive chunking:** Falcon generates speech one sentence at a time and waits for punctuation. predictive_chunking can be "strict" (default; waits one more character when an ending like "Dr." or "2 p.m." is ambiguous) or "lenient" (guesses immediately; recommended for voice agents). Buffer settings min_buffer_size (0 to 1000 characters, default 100) and max_buffer_delay_in_ms (0 to 1000, default 300) flush unpunctuated text. These go at the top level of the frame, not inside voice_config.

**Murf Falcon, word timestamps:** Sending "add_word_timestamps": true on a WebSocket text frame makes Falcon return separate timestamp frames with each spoken word's start_s and end_s, useful to know what the user heard before interrupting. They work in every locale except Chinese, Japanese and Korean.

**Murf Falcon, framework advice:** Murf says that with LiveKit or Pipecat you should turn off the framework's own sentence tokenizer or text aggregation and stream LLM tokens straight to Falcon, because splitting twice adds delay. Keep one WebSocket per call to save 30 to 80 ms of handshake per request.

**Murf API, Synthesize (Gen2):** POST https://api.murf.ai/v1/speech/generate returns a link to the audio file, available for 72 hours. A request can include up to 3,000 characters. Setting encodeAsBase64 to true returns audio inline instead, which Murf says also gives zero retention of audio on its servers. Base64 and gzip are Synthesize-only.

**Murf API, output formats and sample rates:** Supported formats are WAV (default), MP3, FLAC, ALAW, ULAW, OGG and PCM, in mono or stereo. The guides list sample rates 8000, 24000, 44100 and 48000 Hz; the streaming API reference also lists 16000 as valid. Streaming defaults to 24000 Hz.

**Murf API, character limit:** The FAQ says the API supports up to 3,000 characters per request; longer text should be split into multiple requests. The help center also lists "Character limit exceeded (more than 3000 characters)" as a cause of 400 errors.

Sources: https://murf.ai/api/docs/text-to-speech/overview , https://murf.ai/api/docs/text-to-speech/streaming , https://murf.ai/api/docs/text-to-speech/web-sockets , https://murf.ai/api/docs/text-to-speech/web-sockets/advanced-settings , https://murf.ai/api/docs/text-to-speech/synthesize , https://murf.ai/api/docs/text-to-speech/latency , https://murf.ai/api/docs/api-reference/text-to-speech/stream , https://murf.ai/api/docs/resources/faq , https://murf.ai/api/docs/changelog , https://help.murf.ai/api-error-codes
