/**
 * WakeWordDetector: Detects configured wake words (default "Mira", with phonetic variations like "Myra", "Meera")
 * in transcribed text. Ignores unrelated speech before the wake word is detected.
 * Once activated, starts command collection and extracts subsequent command segments.
 * Handles repeated wake words, partial transcriptions, and punctuation gracefully.
 */

import type { WakeWordDetectionResult, WakeWordOptions } from "./types";

// Comprehensive phonetic and acoustic variants for "Mira" produced by STT engines (Google Speech, Whisper, Scribe):
export const DEFAULT_WAKE_WORDS = [
  "mira",
  "mirror",
  "myra",
  "meera",
  "mera",
  "mirra",
  "miira",
  "miera",
  "mirah",
  "meira",
  "mayra",
  "amira",
  "ameera",
  "neera",
  "nira",
  "mila",
  "mita",
  "mida",
  "mara",
  "mura",
  "marah",
  "mehra",
  "meer",
  "mir",
  "myrrh",
  "maria",
];

// Multi-word splits Whisper occasionally emits for "Mira" (especially tiny.en).
const SPLIT_WAKE_PATTERNS = [
  /\b(?:(?:hey|hi|hello|ok|okay)\s+)?(me\s+ra|me\s+raw|me\s+rah|mi\s+ra|mi\s+raw|mi\s+rah)\b/i,
];

// Canonical targets for tightly constrained single-token fuzzy matching.
const FUZZY_WAKE_TARGETS = ["mira", "myra", "mera"];

// Common English words within edit distance 1 of a fuzzy target that shouldn't wake Mira.
const FUZZY_STOPLIST = new Set([
  "mere",
  "more",
  "mark",
  "mary",
  "make",
  "many",
  "mine",
  "mind",
  "milk",
  "mild",
  "mile",
  "mini",
  "mint",
  "miss",
  "mist",
  "near",
  "name",
  "next",
  "nine",
  "nice",
  "news",
  "note",
  "none",
  "meta",
  "mega",
  "mesa",
  "hero",
  "zero",
]);

function levenshteinDistance(a: string, b: string): number {
  if (a === b) return 0;
  if (a.length === 0) return b.length;
  if (b.length === 0) return a.length;

  const prev = new Array<number>(b.length + 1);
  const curr = new Array<number>(b.length + 1);
  for (let j = 0; j <= b.length; j++) prev[j] = j;

  for (let i = 1; i <= a.length; i++) {
    curr[0] = i;
    for (let j = 1; j <= b.length; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      curr[j] = Math.min(
        curr[j - 1] + 1,
        prev[j] + 1,
        prev[j - 1] + cost
      );
    }
    for (let j = 0; j <= b.length; j++) prev[j] = curr[j];
  }
  return prev[b.length];
}

export class WakeWordDetector {
  private wakeWords: string[];
  private isCollecting = false;
  private detectedWakeWord: string | null = null;
  private lastDetectedAt = 0;

  constructor(options?: WakeWordOptions) {
    this.wakeWords = options?.wakeWords?.length
      ? options.wakeWords.map((w) => w.trim().toLowerCase())
      : [...DEFAULT_WAKE_WORDS];
  }

  public getWakeWords(): string[] {
    return [...this.wakeWords];
  }

  public addWakeWord(word: string): void {
    const clean = word.trim().toLowerCase();
    if (clean && !this.wakeWords.includes(clean)) {
      this.wakeWords.push(clean);
    }
  }

  public removeWakeWord(word: string): void {
    const clean = word.trim().toLowerCase();
    this.wakeWords = this.wakeWords.filter((w) => w !== clean);
    if (this.wakeWords.length === 0) {
      this.wakeWords = [...DEFAULT_WAKE_WORDS];
    }
  }

  public setWakeWords(words: string[]): void {
    const cleaned = words.map((w) => w.trim().toLowerCase()).filter(Boolean);
    this.wakeWords = cleaned.length ? cleaned : [...DEFAULT_WAKE_WORDS];
  }

  public getIsCollecting(): boolean {
    return this.isCollecting;
  }

  public getLastDetectedAt(): number {
    return this.lastDetectedAt;
  }

  /**
   * Resets the detector state to wait for the next wake word.
   */
  public reset(): void {
    this.isCollecting = false;
    this.detectedWakeWord = null;
  }

  /**
   * Evaluates a transcription segment:
   * - If not yet activated, scans for the configured wake word.
   *   If not found, ignores the speech completely.
   *   If found, triggers activation and extracts text following the wake word.
   * - If already activated, collects speech, stripping any repeated wake words.
   */
  public processTranscription(rawText: string): WakeWordDetectionResult {
    const trimmed = (rawText || "")
      .replace(/\[.*?\]/g, "")
      .replace(/\s+/g, " ")
      .trim();
    if (!trimmed) {
      return {
        detected: false,
        isNewActivation: false,
        rawText,
      };
    }

    if (!this.isCollecting) {
      const matchInfo = this.findWakeWordMatch(trimmed);

      if (!matchInfo) {
        // Before detecting the wake word, ignore unrelated speech
        console.log(`[WakeWordDetector] Speech ignored (waiting for 'Mira'): "${trimmed}"`);
        return {
          detected: false,
          isNewActivation: false,
          rawText,
        };
      }

      // Wake word detected!
      const { matchedWord, endIndex } = matchInfo;
      this.isCollecting = true;
      this.detectedWakeWord = matchedWord;
      this.lastDetectedAt = Date.now();

      // Extract command portion that follows the wake word in this segment
      let commandPart = trimmed.substring(endIndex).trim();

      // Clean leading possessive suffix, punctuation, whitespace, or repeated wake words
      commandPart = this.stripLeadingWakeWordsAndPunctuation(commandPart);

      console.log(
        `[WakeWordDetector] Wake word "${matchedWord}" detected! Command collection started. Initial command segment: "${commandPart}"`
      );

      return {
        detected: true,
        isNewActivation: true,
        wakeWord: matchedWord,
        commandPart,
        rawText,
      };
    }

    // Already in COLLECTING_COMMAND state
    // Handle repeated wake words if user spoke "Mira" again at the start of a subsequent segment
    const commandPart = this.stripLeadingWakeWordsAndPunctuation(trimmed);

    return {
      detected: true,
      isNewActivation: false,
      wakeWord: this.detectedWakeWord || this.wakeWords[0],
      commandPart,
      rawText,
    };
  }

  private findWakeWordMatch(text: string): { matchedWord: string; endIndex: number } | null {
    // 1. Exact word-boundary match against configured wake words
    const pattern = new RegExp(
      `(?:\\b(?:hey|hi|hello|ok|okay)\\s+)?\\b(${this.wakeWords.map(escapeRegExp).join("|")})\\b`,
      "i"
    );
    const match = pattern.exec(text);
    if (match) {
      return { matchedWord: match[1], endIndex: match.index + match[0].length };
    }

    // 2. Multi-word splits ("me ra", "mi raw", etc.)
    for (const splitPattern of SPLIT_WAKE_PATTERNS) {
      const splitMatch = splitPattern.exec(text);
      if (splitMatch) {
        return { matchedWord: splitMatch[1], endIndex: splitMatch.index + splitMatch[0].length };
      }
    }

    // 3. Constrained fuzzy match (edit distance <= 1 for 4-5 char m*/n* tokens)
    const tokenRegex = /\b([a-z]{4,5})\b/gi;
    let tokenMatch: RegExpExecArray | null;
    while ((tokenMatch = tokenRegex.exec(text)) !== null) {
      const rawToken = tokenMatch[1];
      const lowerToken = rawToken.toLowerCase();
      if (FUZZY_STOPLIST.has(lowerToken)) {
        continue;
      }
      if (!lowerToken.startsWith("m") && !lowerToken.startsWith("n")) {
        continue;
      }
      const isClose = FUZZY_WAKE_TARGETS.some(
        (target) => levenshteinDistance(lowerToken, target) <= 1
      );
      if (isClose) {
        return {
          matchedWord: rawToken,
          endIndex: tokenMatch.index + rawToken.length,
        };
      }
    }

    return null;
  }

  /**
   * Removes any leading wake words (handling repeated wake words), possessive 's,
   * and separator punctuation.
   */
  private stripLeadingWakeWordsAndPunctuation(text: string): string {
    let result = text.trim();
    let changed = true;

    while (changed) {
      changed = false;

      // 0. Strip leading possessive suffix left from Whisper transcribing "Mira's ..."
      const strippedPossessive = result.replace(/^['\u2019]s\b\s*/i, "").trim();
      if (strippedPossessive !== result) {
        result = strippedPossessive;
        changed = true;
      }

      // 1. Strip leading punctuation (keep leading minus before digits like "-5")
      const strippedPunct = result.replace(/^(?:[,.:;!?]+\s*|[\-\u2013\u2014]+(?:\s+|$))/, "").trim();
      if (strippedPunct !== result) {
        result = strippedPunct;
        changed = true;
      }

      // 2. Strip leading conversational greetings: "hey", "hi", "hello", "ok", "okay"
      const strippedGreeting = result.replace(/^(?:hey|hi|hello|ok|okay)\s+/i, "").trim();
      if (strippedGreeting !== result) {
        result = strippedGreeting;
        changed = true;
      }

      // 3. Strip any leading wake word
      for (const w of this.wakeWords) {
        const regex = new RegExp(`^${escapeRegExp(w)}\\b`, "i");
        if (regex.test(result)) {
          result = result.replace(regex, "").trim();
          changed = true;
        }
      }

      // 4. Strip leading split wake-word phrases
      for (const splitPattern of SPLIT_WAKE_PATTERNS) {
        const leadingSplit = new RegExp(`^${splitPattern.source}`, "i");
        if (leadingSplit.test(result)) {
          result = result.replace(leadingSplit, "").trim();
          changed = true;
        }
      }
    }

    return result;
  }
}

function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export const wakeWordDetector = new WakeWordDetector();
