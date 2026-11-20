# Murf voices, voice IDs, locales and Hindi support

**Murf voices, how a voice is identified:** Every Murf voice has a voice ID of the form locale-name, such as en-IN-samar, en-US-matthew or hi-IN-namrita. Checked live on 20 Nov 2026: GET /v1/speech/voices?model=FALCON returns voiceIds in that form (en-IN-samar, hi-IN-namrita), and the voice library and playground show the display name (Samar, Namrita). Both forms work in a FALCON stream: en-IN-samar and Samar both returned audio. Murf's docs also say both Gordon and en-US-gordon work for Falcon.

**Murf voices, each model has its own catalog:** Falcon 2.1 and Gen2 have separate voice catalogs. Falcon voices are for real-time agents; Gen2 voices are for studio voiceover. A voice that exists only in one catalog fails on the other model. Fetch the right list with GET https://api.murf.ai/v1/speech/voices?model=falcon-2.1 (streaming) or ?model=gen2 (synthesis), sending the api-key header.

**Murf voices, what the List Voices response contains:** Each voice object has voiceId, displayName, gender (Male, Female or NonBinary), locale (the base locale), and supportedLocales, a map from each locale the voice can speak to its availableStyles and a readable detail. The older top-level fields accent, availableStyles and displayLanguage are deprecated in favor of supportedLocales.

**Murf voices, locale codes:** Locales look like en-US, en-UK (Murf uses en-UK, not en-GB), en-IN, en-AU, en-SCOTT (Scotland), hi-IN (Hindi), hi-LATN (Hinglish, Hindi in Latin script), ta-IN, te-IN, kn-IN, ml-IN, mr-IN, bn-IN, gu-IN, pa-IN, or-IN, as-IN, fr-FR, de-DE, es-ES, es-MX, ja-JP, ko-KR, zh-CN and ar-XA. The field is called locale; the older multiNativeLocale field was deprecated in March 2026.

**Murf voices, multi-native or multilingual voices:** A Murf voice is trained in one native language but, through Murf's Multilingual technology, can speak the other locales listed in its supportedLocales with native pronunciation. Set locale to choose the language. Falcon 2.1 voices can also switch languages inside a single sentence, for example Hindi and English, like a bilingual speaker.

**Murf Falcon, Hindi and Hinglish voices:** The Falcon 2.1 library has separate sections for Hindi - India (hi-IN) and Hinglish - India (hi-LATN). Falcon voices listing hi-IN include Aman, Ayushi, Chirag, Jaya, Khyati, Namrita, Neeta, Poonam, Pranav, Rachna, Shweta, Aarav, Abhinav, Abirami, Alia, Anisha, Anusha, Arohi, Debarati, Eashwar, Isha, Ishani, Karthikeyan, Madhavan, Nikhil, Pooja, Prathamesh, Priya, Samar and Sarvesh. Voices listing hi-LATN include Abhinav, Anisha, Anusha, Ayushi, Karthikeyan, Nikhil, Pooja, Prathamesh and Samar.

**Murf Falcon, Indian English voices:** Falcon 2.1 voices in the English - India section include Aarav, Abhinav, Anisha, Anusha, Nikhil, Pooja, Priya, Samar, Chirag, Hardik, Jaya, Neeta, Nimisha, Poonam, Pranav, Prathamesh and Rachna. Samar, for example, lists en-IN, hi-IN, hi-LATN, ar-XA, as-IN and several other Indian locales. All Falcon voices have the Conversational style.

**Murf Gen2, Hindi voices:** Gen2 Hindi voices include hi-IN-kabir, hi-IN-ayushi, hi-IN-shaan, hi-IN-rahul, hi-IN-shweta and hi-IN-amit, plus some English-native Gen2 voices that list hi-IN as a supported locale (for example en-US-naomi, en-US-alicia, en-US-michelle). The Gen2 library has no Hinglish (hi-LATN) section. Samar and Matthew appear in the Falcon catalog, not the Gen2 catalog.

**Murf, Indian language coverage:** The Falcon 2.1 library has sections for Hindi, Hinglish, English (India), Tamil, Bangla, Gujarati, Kannada, Malayalam, Marathi, Assamese, Odia, Punjabi and Telugu. Speech to Text's Finch-Indic covers English (India) plus Hindi, Assamese, Bengali, Gujarati, Kannada, Malayalam, Marathi, Odia, Punjabi, Tamil and Telugu.

**Murf Falcon, write Hindi in Devanagari:** Murf recommends sending Hindi in Devanagari rather than romanized Hindi ("aap kaise ho"). Romanized Indic text is first transliterated back to native script, which costs accuracy and adds 5 to 10 ms to time-to-first-audio. For Hinglish, write Hindi words in Devanagari and English words, brands and product names in Latin script.

**Murf voices, styles:** Gen2 voices have multiple styles such as Conversational, Narration, Promo, Calm, Sad, Angry, Newscast, Inspirational and Meditative, depending on the voice. Falcon 2.1 has only the Conversational style, so tone must be set through wording.

**Murf voices, how many:** Figures differ by page. The API overview says 150+ voices in 35 languages and 20+ styles. The help center's API page says 200+ voices and 40+ languages and accents. Murf Studio pages say 300+ voices across 33 languages. These are different products and dates, so give the number together with its source.

**Murf voices, retired voices:** In Murf Studio, if a voice actor ends their collaboration with Murf, the voice is retired after notice to customers. Murf says all Studio voices are used with each voice actor's consent.

Sources: https://murf.ai/api/docs/voices-styles/overview , https://murf.ai/api/docs/voices-styles/voice-library , https://murf.ai/api/docs/api-reference/voices/get-voices , https://murf.ai/api/docs/api-reference/text-to-speech/stream , https://murf.ai/api/docs/text-to-speech/errors , https://murf.ai/api/docs/text-to-speech/latency , https://murf.ai/api/docs/resources/best-practices , https://murf.ai/api/docs/speech-to-text/languages , https://help.murf.ai/murf-api-languages , https://help.murf.ai/what-are-retired-voices-on-murf-studio
