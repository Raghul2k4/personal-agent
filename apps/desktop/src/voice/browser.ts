/**
 * Web Speech implementation of the voice provider.
 *
 * Works in Chromium browsers that expose SpeechRecognition and speechSynthesis.
 * WebView2 may expose only TTS; recognition then reports unavailable and the
 * push-to-talk button is disabled instead of throwing.
 */
import type { SpeechProvider, VoiceTranscript } from "./types";

interface RecognitionAlternative {
  transcript: string;
}

interface RecognitionResult {
  0: RecognitionAlternative;
  isFinal: boolean;
}

interface RecognitionEvent {
  results: ArrayLike<RecognitionResult>;
}

interface RecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: RecognitionEvent) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
}

type RecognitionConstructor = new () => RecognitionLike;

interface SpeechWindow extends Window {
  SpeechRecognition?: RecognitionConstructor;
  webkitSpeechRecognition?: RecognitionConstructor;
}

const VOICE_LANG = "voice-lang";
const VOICE_RATE = "voice-rate";

function recognitionConstructor(): RecognitionConstructor | undefined {
  if (typeof window === "undefined") return undefined;
  const speechWindow = window as SpeechWindow;
  return speechWindow.SpeechRecognition ?? speechWindow.webkitSpeechRecognition;
}

export class BrowserSpeechProvider implements SpeechProvider {
  private recognition: RecognitionLike | null = null;
  private listening = false;

  get available(): boolean {
    return (
      typeof window !== "undefined" &&
      "speechSynthesis" in window &&
      recognitionConstructor() !== undefined
    );
  }

  get ttsAvailable(): boolean {
    return typeof window !== "undefined" && "speechSynthesis" in window;
  }

  get lang(): string {
    return localStorage.getItem(VOICE_LANG) || navigator.language || "en-US";
  }

  setLang(lang: string): void {
    localStorage.setItem(VOICE_LANG, lang);
  }

  get rate(): number {
    return Number(localStorage.getItem(VOICE_RATE) ?? "1");
  }

  setRate(rate: number): void {
    localStorage.setItem(VOICE_RATE, String(rate));
  }

  start(onTranscript: (transcript: VoiceTranscript) => void): void {
    const Constructor = recognitionConstructor();
    if (!Constructor) return;
    this.cancel();
    const recognition = new Constructor();
    recognition.lang = this.lang;
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.onresult = (event) => {
      let text = "";
      let final = false;
      for (let i = 0; i < event.results.length; i += 1) {
        text += event.results[i][0].transcript;
        final = final || event.results[i].isFinal;
      }
      onTranscript({ text: text.trim(), final });
    };
    recognition.onerror = () => {
      this.listening = false;
    };
    recognition.onend = () => {
      this.listening = false;
    };
    this.recognition = recognition;
    this.listening = true;
    recognition.start();
  }

  stop(): void {
    this.listening = false;
    this.recognition?.stop();
  }

  isListening(): boolean {
    return this.listening;
  }

  cancel(): void {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
  }

  isSpeaking(): boolean {
    return (
      typeof window !== "undefined" &&
      "speechSynthesis" in window &&
      window.speechSynthesis.speaking
    );
  }

  speak(text: string): void {
    if (!text.trim() || !this.ttsAvailable) return;
    this.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = this.lang;
    utterance.rate = this.rate;
    const preferred = localStorage.getItem("voice-name");
    const voices = window.speechSynthesis.getVoices();
    const match = preferred
      ? voices.find((voice) => voice.name === preferred)
      : undefined;
    if (match) utterance.voice = match;
    window.speechSynthesis.speak(utterance);
  }
}

export const browserSpeech = new BrowserSpeechProvider();
