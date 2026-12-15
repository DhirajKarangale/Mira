/**
 * Re-export wrapper for backwards compatibility.
 * Shared ElevenLabs key/quota logic lives in @/lib/elevenlabsKeys so both
 * STT (modules/mic) and TTS (modules/voice) remain completely independent.
 */

export {
  FREE_TIER_KEY_LIMIT,
  PROACTIVE_ROTATION_THRESHOLD,
  KNOWN_DEAD_KEYS,
  KNOWN_EXHAUSTED_KEYS,
  getKeyStatus,
  isKeyRotationError,
  KeyQuotaManager,
  keyQuotaManager,
  keyQuotaManager as ttsKeyManager,
  type KeyQuotaInfo,
  type KeyRotationState,
  type KeyRotationCheckResult,
  type SubscriptionCheckResult,
} from "@/lib/elevenlabsKeys";
