import type { SurakshaLanguage } from "./surakshaTypes";

/**
 * One-tap answers for the days she does not feel like talking.
 *
 * Chips above the mic carry most of a check-in: an older parent holding a tablet finds a button
 * easier than a sentence, and the words that come back are hers either way — each chip sends
 * exactly what it says.
 */
export const QUICK_ANSWERS: { id: string; text: Record<SurakshaLanguage, string> }[] = [
  { id: "medicine", text: { "hi-IN": "दवा ले ली", "en-IN": "Medicine taken" } },
  { id: "fine", text: { "hi-IN": "तबीयत ठीक है", "en-IN": "Feeling fine" } },
  { id: "ate", text: { "hi-IN": "खाना खा लिया", "en-IN": "I've eaten" } },
  { id: "slept", text: { "hi-IN": "नींद अच्छी आई", "en-IN": "Slept well" } },
  { id: "pain", text: { "hi-IN": "थोड़ा दर्द है", "en-IN": "A little pain" } },
  { id: "tired", text: { "hi-IN": "थकान लग रही है", "en-IN": "Feeling tired" } },
];
