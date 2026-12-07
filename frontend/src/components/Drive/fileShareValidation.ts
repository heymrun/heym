import type { CreateShareRequest } from "@/types/file";

export interface ShareLimitsInput {
  expiresHours?: string | null;
  maxDownloads?: string | null;
}

export interface ShareLimitValidation {
  value: number | null;
  error: string | null;
}

export interface ShareLimitsValidationResult {
  isValid: boolean;
  expiresHours: number | null;
  maxDownloads: number | null;
  errors: {
    expiresHours?: string;
    maxDownloads?: string;
  };
  errorMessage: string | null;
}

/** PostgreSQL `int` column limit for file-share download counts. */
export const MAX_SHARE_DOWNLOADS = 2_147_483_647;

/**
 * Whole hours from now until the end of year 9999. Past that, the backend's
 * `timedelta` overflows and the share can never expire inside the database range.
 */
export function maxShareExpiresHours(now: Date = new Date()): number {
  const endOf9999 = Date.UTC(9999, 11, 31, 23, 59, 59, 999);
  return Math.floor((endOf9999 - now.getTime()) / 3_600_000);
}

export interface ShareLimitOptions {
  /** Inclusive upper bound; values above it are rejected. */
  max?: number;
  /** Message shown when the value is above `max`. */
  maxMessage?: string;
}

/**
 * Validates a share limit field (e.g. expires_hours or max_downloads).
 * Accepts whole numbers >= 1. Blank/empty values are treated as optional (null value, no error).
 * Rejects decimals, zero, negative numbers, and non-numeric input.
 */
export function validateShareLimit(
  raw: string | null | undefined,
  fieldLabel: string,
  options: ShareLimitOptions = {},
): ShareLimitValidation {
  if (raw == null) {
    return { value: null, error: null };
  }
  const trimmed = raw.trim();
  if (trimmed === "") {
    return { value: null, error: null };
  }

  // Reject decimals, scientific notation, negative signs, non-digits.
  // Only allow optional leading '+' and ASCII digits.
  if (!/^\+?\d+$/.test(trimmed)) {
    return {
      value: null,
      error: `${fieldLabel} must be a whole number of 1 or more`,
    };
  }

  const num = Number(trimmed);
  if (!Number.isFinite(num) || !Number.isInteger(num) || num < 1 || num > Number.MAX_SAFE_INTEGER) {
    return {
      value: null,
      error: `${fieldLabel} must be a whole number of 1 or more`,
    };
  }

  if (options.max !== undefined && num > options.max) {
    return {
      value: null,
      error:
        options.maxMessage ?? `${fieldLabel} must be ${options.max.toLocaleString()} or less`,
    };
  }

  return { value: num, error: null };
}

/**
 * Validates both expires_hours and max_downloads fields for single or bulk file sharing.
 * Applies the same two upper limits as the backend: expiry must fall within year 9999
 * and downloads must fit the database `int` column.
 */
export function validateShareLimits(input: ShareLimitsInput): ShareLimitsValidationResult {
  const expires = validateShareLimit(input.expiresHours, "Expires (hours)", {
    max: maxShareExpiresHours(),
    maxMessage: "Expires (hours) is too large: the expiry date would be after year 9999",
  });
  const downloads = validateShareLimit(input.maxDownloads, "Max downloads", {
    max: MAX_SHARE_DOWNLOADS,
    maxMessage: "Max downloads must be 2,147,483,647 or less",
  });

  const errors: { expiresHours?: string; maxDownloads?: string } = {};
  if (expires.error) {
    errors.expiresHours = expires.error;
  }
  if (downloads.error) {
    errors.maxDownloads = downloads.error;
  }

  const errorMessage = expires.error ?? downloads.error ?? null;

  return {
    isValid: !expires.error && !downloads.error,
    expiresHours: expires.value,
    maxDownloads: downloads.value,
    errors,
    errorMessage,
  };
}

/**
 * Builds the CreateShareRequest payload when limits are valid.
 * Preserves blank optional fields as undefined/omitted.
 */
export function buildCreateSharePayload(
  validation: ShareLimitsValidationResult,
  basicAuthPassword?: string,
): CreateShareRequest {
  const payload: CreateShareRequest = {};
  if (validation.expiresHours !== null) {
    payload.expires_hours = validation.expiresHours;
  }
  if (basicAuthPassword) {
    payload.basic_auth_password = basicAuthPassword;
  }
  if (validation.maxDownloads !== null) {
    payload.max_downloads = validation.maxDownloads;
  }
  return payload;
}
