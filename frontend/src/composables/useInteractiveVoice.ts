import { createInteractiveVoice, type InteractiveVoice } from "@/composables/interactiveVoice";
import { isBuiltInVoiceId } from "@/lib/builtInVoices";
import { recordingToWav } from "@/lib/wavRecording";
import { voiceApi } from "@/services/api";
import { useAuthStore } from "@/stores/auth";

/** Heym's hands-free voice session: the microphone loop over Heym's speech-to-text API. */
export function useInteractiveVoice(onUtterance: (text: string) => void): InteractiveVoice {
  const authStore = useAuthStore();
  return createInteractiveVoice(async (audio) => {
    // With the built-in voice, the Heym instance transcribes too, and it reads WAV.
    const builtIn = isBuiltInVoiceId(authStore.user?.tts_voice_id);
    return voiceApi.stt(builtIn ? await recordingToWav(audio) : audio);
  }, onUtterance);
}
