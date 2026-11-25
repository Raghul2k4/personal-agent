/** Replaceable voice provider contract. */

export interface VoiceTranscript {
  text: string;
  final: boolean;
}

export interface SpeechProvider {
  readonly available: boolean;
  start(onTranscript: (transcript: VoiceTranscript) => void): void;
  stop(): void;
  cancel(): void;
  speak(text: string): void;
  isSpeaking(): boolean;
}
