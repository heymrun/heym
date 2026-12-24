/** The speech model Heym ships with; mirrors backend/app/services/text_to_speech_service.py. */
export interface VoiceChoice {
  value: string;
  label: string;
}

/** In the user's voice setting, a built-in voice id starts with this; other ids are ElevenLabs'. */
const BUILT_IN_PREFIX = "heym:";

/** Every voice speaks every language. */
export const BUILT_IN_VOICES: VoiceChoice[] = [
  ...[1, 2, 3, 4, 5].map((n) => ({ value: `F${n}`, label: `Female ${n}` })),
  ...[1, 2, 3, 4, 5].map((n) => ({ value: `M${n}`, label: `Male ${n}` })),
];

/** The built-in voices as values of the user's voice setting. */
export const BUILT_IN_VOICE_IDS: VoiceChoice[] = BUILT_IN_VOICES.map((voice) => ({
  value: `${BUILT_IN_PREFIX}${voice.value}`,
  label: voice.label,
}));

export function isBuiltInVoiceId(voiceId: string | null | undefined): boolean {
  return !!voiceId?.startsWith(BUILT_IN_PREFIX);
}
