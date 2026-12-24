# Chat Voice (TTS & STT)

The Chat tab can read messages aloud and run a hands-free interactive voice mode. You choose who speaks and listens:

| Provider | Speaks with | Listens with | Needs |
|----------|-------------|--------------|-------|
| **Heym** (built-in) | Five female and five male voices | A Whisper model | Nothing. Both run on your Heym instance: offline, free, and no text or recording leaves it |
| **[ElevenLabs](https://elevenlabs.io)** | The voices of your ElevenLabs account | Scribe speech-to-text | An ElevenLabs credential |

## Setup

1. Open **Settings** (your avatar, top right) → **Voice** tab.
2. Choose the **Voice provider**.
   - **Heym**: pick a female or male **Voice** and press **Listen** to hear it.
   - **ElevenLabs**: pick a credential, or click **Add credential** to create one, then choose a **Voice** from your account. The API key needs the **Text to Speech**, **Speech to Text**, and **Voices** permissions enabled in your ElevenLabs account.
3. Click **Save Voice Settings**.

If you press a voice button before setting this up, the Voice tab opens automatically so you can finish configuring.

The ElevenLabs API key is stored encrypted and never reaches the browser — all calls are proxied through the Heym backend. See [Credentials](./credentials.md) and [Settings](./user-settings.md).

## Read a message aloud

Every message (yours and the assistant's) has a speaker button under it, beside its time. Click it to play the message; click again — or play another message — to stop. The language is detected from the text, so one voice reads every message in its own language.

The built-in voices speak 31 languages, listed on the [Converter page](../nodes/converter-node.md#text-to-speech). Chinese is not one of them. They leave out Markdown marks and code blocks, and read a message of up to 10,000 characters.

## Interactive voice mode

The waveform button in the chat input opens a full-screen, hands-free voice mode (light/dark and mobile aware):

1. It listens through your microphone and detects when you stop speaking.
2. Your speech is transcribed by the provider you chose. The language is detected from what you say.
3. The transcript is sent as a normal chat message in the **same conversation**.
4. The assistant's reply is read back aloud, then it resumes listening.

Use the **mute** button to pause listening and the **✕** to exit (which releases the microphone). Recording works in all modern browsers, including Firefox.

## Notes

- Voice and credential selection are per-user preferences; the active conversation, model, and credential for the LLM are unchanged.
- The built-in voice uses the CPU of your Heym instance, so a small server takes longer to start speaking and to transcribe.
- The built-in voice is AI-generated. Tell people when they hear it from you, and see [Using the voice responsibly](../nodes/converter-node.md#using-the-voice-responsibly).
- ElevenLabs usage (both TTS and STT) is billed to your own ElevenLabs account.

## Related

- [Chat Tab](../tabs/chat-tab.md) – Dashboard chat where voice lives
- [Credentials](./credentials.md) – How API keys are stored and referenced
- [Settings](./user-settings.md) – Where the Voice tab lives
- [Converter](../nodes/converter-node.md) – Turn text into an audio file, or a recording into text, in a workflow
