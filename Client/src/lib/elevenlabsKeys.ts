/**
 * Shared ElevenLabs API Key Rotation & Quota Manager
 *
 * Provider-neutral utility shared by both Speech-to-Text (modules/mic)
 * and Text-to-Speech (modules/voice) so neither module depends on the other.
 */

export interface KeyRotationCheckResult {
  shouldRotate: boolean;
  reason?: string;
}

export interface KeyQuotaInfo {
  charsUsed: number;
  charLimit: number;
  isExhausted: boolean;
  isInvalid: boolean;
  lastUsedAt: string;
  lastCheckedAt?: number;
  remaining?: number;
}

export interface KeyRotationState {
  currentKey: string;
  currentIndex: number;
  totalKeys: number;
  exhausted: boolean;
  charsUsed: number;
  isNearExhaustion: boolean;
}

export interface SubscriptionCheckResult {
  isValid: boolean;
  isExhausted: boolean;
  characterCount: number;
  characterLimit: number;
  remaining: number;
  status: string;
  tier?: string;
}

// ElevenLabs free tier provides 10,000 characters per key.
// Proactively switch at 8,800 characters to prevent 429 quota exceptions.
export const FREE_TIER_KEY_LIMIT = 10000;
export const PROACTIVE_ROTATION_THRESHOLD = 8800;

// List of known dead/revoked keys to automatically filter out
export const KNOWN_DEAD_KEYS = new Set([
  "sk_f385fbc83886c7c21109b062c1c226e4d8985180d23c5800",
  "sk_d78bb7b3810d8f52264c67c2014cf6617ebd8c245e5c63eb",
  "sk_70a8a312368fe3a5e0ff6ebabf17350be63bfa933c3bef77",
  "sk_100f1a4242992ea1b15760eab8b1f691e74fc63847fd14d7",
  "sk_8dde305111688d2df0609142d3585803ee6f2c413e764be3",
  "sk_b9dde3ad58694f35a3a564e6f2ee2b299ce614e67afa3615",
]);

// List of known quota-exhausted keys (0 credits remaining)
export const KNOWN_EXHAUSTED_KEYS = new Set([
  "sk_8911f5d3f0437bb20706afe3333beae2b5f072f2681b998d",
  "sk_6ca600631f751e5493095d580405346bf1138ad0ad9abcf5",
]);

/**
 * Returns the status category of a given ElevenLabs API key.
 */
export function getKeyStatus(key?: string): "valid" | "exhausted" | "blocked" {
  if (!key) return "valid";
  const trimmed = key.trim();
  if (KNOWN_DEAD_KEYS.has(trimmed)) return "blocked";
  if (KNOWN_EXHAUSTED_KEYS.has(trimmed)) return "exhausted";
  return "valid";
}

/**
 * Reusable error-detection function that identifies:
 * - Authentication errors (HTTP 401, 403)
 * - Expired, invalid, or blocked API keys
 * - Exhausted quotas and usage-limit errors (HTTP 429, 402)
 *
 * Returns `shouldRotate: false` for unrelated errors (network failures, malformed requests, invalid text,
 * or voice library restrictions that require a paid plan rather than a new key).
 */
export function isKeyRotationError(
  statusCode: number,
  errorData?: unknown
): KeyRotationCheckResult {
  if (statusCode === 401 || statusCode === 403) {
    return {
      shouldRotate: true,
      reason: `Authentication or access error (HTTP ${statusCode}): invalid, missing, expired, or blocked API key`,
    };
  }

  if (statusCode === 402) {
    return {
      shouldRotate: true,
      reason: "Usage quota exhausted / payment required (HTTP 402)",
    };
  }

  if (statusCode === 429) {
    return {
      shouldRotate: true,
      reason: "Rate limit / quota exceeded (HTTP 429)",
    };
  }

  if (errorData) {
    const errorStr = (
      typeof errorData === "string" ? errorData : JSON.stringify(errorData)
    ).toLowerCase();

    const quotaKeywords = [
      "quota_exceeded",
      "quota exceeded",
      "insufficient_quota",
      "credits_exceeded",
      "out of credits",
      "limit reached",
      "usage limit",
      "invalid_api_key",
      "api_key_invalid",
      "key_revoked",
      "expired",
      "unauthorized",
      "disabled",
      "account_disabled",
      "detected_unusual_activity",
      "blocked_key",
      "exceeds your quota",
      "character limit",
    ];

    for (const kw of quotaKeywords) {
      if (errorStr.includes(kw)) {
        return {
          shouldRotate: true,
          reason: `Quota or key status error in payload: "${kw}"`,
        };
      }
    }
  }

  return { shouldRotate: false };
}

export class KeyQuotaManager {
  private keyUsage: Record<string, KeyQuotaInfo> = {};
  private subscriptionCache: Map<string, { data: SubscriptionCheckResult; expiresAt: number }> =
    new Map();

  constructor() {
    this.loadKeyUsage();
  }

  private loadKeyUsage(): void {
    if (typeof window === "undefined") return;
    try {
      const stored = localStorage.getItem("mira_elevenlabs_key_usage");
      if (stored) {
        this.keyUsage = JSON.parse(stored) || {};
      }
    } catch {}
  }

  private persistKeyUsage(): void {
    if (typeof window === "undefined") return;
    try {
      localStorage.setItem("mira_elevenlabs_key_usage", JSON.stringify(this.keyUsage));
    } catch {}
  }

  /**
   * Stores the current active key and index persistently in localStorage.
   */
  public setActiveKey(key: string, index?: number): void {
    if (!key) return;
    const trimmed = key.trim();
    if (typeof window !== "undefined") {
      try {
        localStorage.setItem("mira_elevenlabs_active_key", trimmed);
        if (index !== undefined && index >= 0) {
          localStorage.setItem("mira_elevenlabs_active_index", String(index));
        }
      } catch {}
    }
  }

  /**
   * Retrieves the current saved active key and index from persistent storage,
   * matching against the provided key pool.
   */
  public getActiveKey(keys: string[]): { key: string; index: number } {
    if (!keys || keys.length === 0) {
      return { key: "", index: 0 };
    }

    const validKeys = this.filterValidKeyList(keys);
    if (validKeys.length === 0) {
      return { key: keys[0] || "", index: 0 };
    }

    if (typeof window !== "undefined") {
      try {
        const storedKey = (localStorage.getItem("mira_elevenlabs_active_key") || "").trim();
        if (storedKey) {
          const idx = validKeys.indexOf(storedKey);
          if (idx !== -1 && !this.isAboutToExhaust(storedKey, 100)) {
            return { key: storedKey, index: idx };
          }
        }

        const storedIdxStr = localStorage.getItem("mira_elevenlabs_active_index");
        if (storedIdxStr !== null) {
          const storedIdx = parseInt(storedIdxStr, 10);
          if (storedIdx >= 0 && storedIdx < validKeys.length) {
            const candidateKey = validKeys[storedIdx];
            if (candidateKey && !this.isAboutToExhaust(candidateKey, 100)) {
              return { key: candidateKey, index: storedIdx };
            }
          }
        }
      } catch {}
    }

    const firstActiveIdx = validKeys.findIndex((k) => !this.isAboutToExhaust(k, 100));
    if (firstActiveIdx !== -1) {
      const active = validKeys[firstActiveIdx];
      this.setActiveKey(active, firstActiveIdx);
      return { key: active, index: firstActiveIdx };
    }

    this.resetExhaustionIfAllExhausted(validKeys);
    const fallback = validKeys[0] || keys[0] || "";
    this.setActiveKey(fallback, 0);
    return { key: fallback, index: 0 };
  }

  /**
   * Filters out known dead or revoked keys.
   */
  public filterValidKeyList(keys: string[]): string[] {
    return keys
      .map((k) => k?.trim())
      .filter(
        (k) =>
          Boolean(k) &&
          !KNOWN_DEAD_KEYS.has(k) &&
          !KNOWN_EXHAUSTED_KEYS.has(k) &&
          !this.keyUsage[k]?.isInvalid
      );
  }

  /**
   * Directly verifies remaining character credits from ElevenLabs user subscription API.
   * Free, does not consume characters or audio generation quota.
   */
  public async checkLiveSubscription(
    apiKey: string,
    force = false
  ): Promise<SubscriptionCheckResult> {
    const trimmed = apiKey?.trim();
    if (!trimmed) {
      return {
        isValid: false,
        isExhausted: true,
        characterCount: 0,
        characterLimit: 0,
        remaining: 0,
        status: "invalid",
      };
    }

    const cached = this.subscriptionCache.get(trimmed);
    if (!force && cached && cached.expiresAt > Date.now()) {
      return cached.data;
    }

    try {
      const res = await fetch("https://api.elevenlabs.io/v1/user/subscription", {
        method: "GET",
        headers: {
          "xi-api-key": trimmed,
        },
        signal: AbortSignal.timeout(6000),
      });

      if (!res.ok) {
        const isAuthError = res.status === 401 || res.status === 403;
        const result: SubscriptionCheckResult = {
          isValid: !isAuthError,
          isExhausted: isAuthError,
          characterCount: 0,
          characterLimit: 0,
          remaining: 0,
          status: isAuthError ? "unauthorized" : `http_${res.status}`,
        };

        if (isAuthError) {
          this.markKeyStatus(trimmed, "invalid");
        }

        this.subscriptionCache.set(trimmed, {
          data: result,
          expiresAt: Date.now() + 60000,
        });
        return result;
      }

      const data = await res.json();
      const count = Number(data?.character_count) || 0;
      const limit = Number(data?.character_limit) || FREE_TIER_KEY_LIMIT;
      const remaining = Math.max(0, limit - count);
      const isExhausted = remaining <= 0;

      const result: SubscriptionCheckResult = {
        isValid: true,
        isExhausted,
        characterCount: count,
        characterLimit: limit,
        remaining,
        status: data?.status || "active",
        tier: data?.tier || "free",
      };

      const usage = this.keyUsage[trimmed] || {
        charsUsed: count,
        charLimit: limit,
        isExhausted,
        isInvalid: false,
        lastUsedAt: new Date().toISOString(),
      };
      usage.charsUsed = count;
      usage.charLimit = limit;
      usage.remaining = remaining;
      usage.isExhausted = isExhausted;
      usage.lastCheckedAt = Date.now();
      this.keyUsage[trimmed] = usage;
      this.persistKeyUsage();

      this.subscriptionCache.set(trimmed, {
        data: result,
        expiresAt: Date.now() + 120000,
      });

      return result;
    } catch (e) {
      console.debug(`[KeyQuotaManager] Live subscription check notice for ${trimmed.slice(0, 8)}:`, e);
      const usage = this.keyUsage[trimmed];
      return {
        isValid: usage ? !usage.isInvalid : true,
        isExhausted: usage ? usage.isExhausted : false,
        characterCount: usage?.charsUsed || 0,
        characterLimit: usage?.charLimit || FREE_TIER_KEY_LIMIT,
        remaining: usage?.remaining ?? FREE_TIER_KEY_LIMIT,
        status: "cached",
      };
    }
  }

  /**
   * Checks if a key is near exhaustion or marked exhausted/invalid.
   * Auto-heals keys marked exhausted > 3 minutes ago so temporary glitches do not brick keys.
   */
  public isAboutToExhaust(key: string, estimatedChars = 100): boolean {
    if (!key) return true;
    const trimmed = key.trim();
    if (KNOWN_DEAD_KEYS.has(trimmed)) return true;

    const usage = this.keyUsage[trimmed];
    if (!usage) return false;

    if (usage.isExhausted && usage.lastUsedAt) {
      const elapsed = Date.now() - new Date(usage.lastUsedAt).getTime();
      if (elapsed > 3 * 60 * 1000) {
        usage.isExhausted = false;
        usage.charsUsed = 0;
        this.persistKeyUsage();
        console.log(`[KeyQuotaManager] Auto-healed key ${trimmed.slice(0, 10)}... after cooldown.`);
      }
    }

    if (usage.isInvalid) return true;
    if (usage.isExhausted) return true;

    const limit = usage.charLimit || FREE_TIER_KEY_LIMIT;
    const threshold = Math.round(limit * 0.88);
    return usage.charsUsed + estimatedChars >= threshold;
  }

  /**
   * Records character usage after a successful synthesis chunk.
   */
  public recordUsage(key: string, chars: number): void {
    if (!key) return;
    const trimmed = key.trim();
    const existing = this.keyUsage[trimmed] || {
      charsUsed: 0,
      charLimit: FREE_TIER_KEY_LIMIT,
      isExhausted: false,
      isInvalid: false,
      lastUsedAt: new Date().toISOString(),
    };

    existing.charsUsed += chars;
    existing.lastUsedAt = new Date().toISOString();

    const limit = existing.charLimit || FREE_TIER_KEY_LIMIT;
    const threshold = Math.round(limit * 0.88);

    if (existing.charsUsed >= threshold) {
      console.warn(
        `[KeyQuotaManager] Key ${trimmed.slice(0, 10)}... has reached ${existing.charsUsed}/${limit} chars. Near exhaustion.`
      );
    }

    this.keyUsage[trimmed] = existing;
    this.persistKeyUsage();
  }

  /**
   * Marks a key status as exhausted or invalid with persistent timestamp.
   */
  public markKeyStatus(key: string, status: "exhausted" | "invalid"): void {
    if (!key) return;
    const trimmed = key.trim();
    const existing = this.keyUsage[trimmed] || {
      charsUsed: 0,
      charLimit: FREE_TIER_KEY_LIMIT,
      isExhausted: false,
      isInvalid: false,
      lastUsedAt: new Date().toISOString(),
    };

    if (status === "exhausted") existing.isExhausted = true;
    if (status === "invalid") existing.isInvalid = true;
    existing.lastUsedAt = new Date().toISOString();

    this.keyUsage[trimmed] = existing;
    this.persistKeyUsage();
  }

  /**
   * Automatically clears exhaustion if all keys in the pool were marked exhausted or invalid.
   */
  public resetExhaustionIfAllExhausted(keys: string[]): boolean {
    if (!keys || keys.length === 0) return false;
    const validKeys = this.filterValidKeyList(keys);
    if (validKeys.length === 0) return false;

    const allExhausted = validKeys.every((k) => {
      const u = this.keyUsage[k];
      return u && (u.isExhausted || u.isInvalid);
    });

    if (allExhausted) {
      console.warn(
        "[KeyQuotaManager] All keys in pool were marked exhausted/invalid. Auto-resetting statuses for smooth continuous rotation."
      );
      this.resetAllKeyStatuses(validKeys);
      return true;
    }
    return false;
  }

  /**
   * Resets all key statuses in the pool.
   */
  public resetAllKeyStatuses(keys?: string[]): void {
    const targetKeys = keys || Object.keys(this.keyUsage);
    for (const k of targetKeys) {
      if (this.keyUsage[k]) {
        this.keyUsage[k].isExhausted = false;
        this.keyUsage[k].isInvalid = false;
        this.keyUsage[k].charsUsed = 0;
      }
    }
    this.persistKeyUsage();
    console.log("[KeyQuotaManager] All key statuses in pool reset to active.");
  }

  /**
   * Checks if all keys are exhausted (always false to keep pool alive and resilient).
   */
  public isExhausted(): boolean {
    return false;
  }

  public getKeyUsage(key: string): KeyQuotaInfo | undefined {
    return this.keyUsage[key?.trim()];
  }

  public getAllKeyUsage(): Record<string, KeyQuotaInfo> {
    this.loadKeyUsage();
    return { ...this.keyUsage };
  }
}

export const keyQuotaManager = new KeyQuotaManager();
