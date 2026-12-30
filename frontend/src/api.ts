import type {
  OtpRequestResponse,
  OtpVerifyResponse,
  PredictResponse,
  PublicConfig,
  UserSummary,
} from "./types";

export class ApiError extends Error {
  readonly status: number;
  readonly errorCode: string;
  readonly retryAfterSeconds: number | null;

  constructor(
    status: number,
    errorCode: string,
    message: string,
    retryAfterSeconds: number | null = null
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.errorCode = errorCode;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

async function parseApiError(response: Response): Promise<ApiError> {
  const retryHeader = response.headers.get("Retry-After");
  const parsedRetry = retryHeader ? Number.parseInt(retryHeader, 10) : NaN;
  const retryAfter = Number.isFinite(parsedRetry) && parsedRetry > 0 ? parsedRetry : null;

  try {
    const body = (await response.json()) as {
      error_code?: unknown;
      message?: unknown;
    };
    const errorCode =
      typeof body.error_code === "string" ? body.error_code : "request_failed";
    const message =
      typeof body.message === "string"
        ? body.message
        : "Something went wrong. Please try again.";
    return new ApiError(response.status, errorCode, message, retryAfter);
  } catch {
    return new ApiError(
      response.status,
      "request_failed",
      "Could not complete the request. Please check your connection and try again.",
      retryAfter
    );
  }
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      credentials: "same-origin",
    });
  } catch {
    throw new ApiError(
      0,
      "network_error",
      "Unable to reach the server. Check your connection and try again."
    );
  }

  if (!response.ok) {
    throw await parseApiError(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export function fetchPublicConfig(): Promise<PublicConfig> {
  return apiFetch<PublicConfig>("/api/v1/config", { method: "GET" });
}

export interface RequestOtpInput {
  email: string;
  mode: "signup" | "signin";
  terms_accepted: boolean;
  privacy_accepted: boolean;
  terms_version?: string;
  privacy_version?: string;
}

export function requestOtp(input: RequestOtpInput): Promise<OtpRequestResponse> {
  return apiFetch<OtpRequestResponse>("/api/v1/auth/otp/request", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export interface VerifyOtpInput {
  email: string;
  code: string;
  terms_accepted: boolean;
  privacy_accepted: boolean;
  terms_version?: string;
  privacy_version?: string;
}

export function verifyOtp(input: VerifyOtpInput): Promise<OtpVerifyResponse> {
  return apiFetch<OtpVerifyResponse>("/api/v1/auth/otp/verify", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

export function logoutSession(accessToken: string | null): Promise<void> {
  const headers: Record<string, string> = {};
  if (accessToken) {
    headers.Authorization = `Bearer ${accessToken}`;
  }
  return apiFetch<void>("/api/v1/auth/logout", {
    method: "POST",
    headers,
  });
}

export function fetchCurrentUser(accessToken: string): Promise<UserSummary> {
  return apiFetch<UserSummary>("/api/v1/account/me", {
    method: "GET",
    headers: { Authorization: `Bearer ${accessToken}` },
  });
}

export interface SubmitConsentInput {
  terms_accepted: boolean;
  privacy_accepted: boolean;
  terms_version: string;
  privacy_version: string;
}

export function submitConsent(
  accessToken: string,
  input: SubmitConsentInput
): Promise<UserSummary> {
  return apiFetch<UserSummary>("/api/v1/account/consent", {
    method: "POST",
    headers: {
      Authorization: `Bearer ${accessToken}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(input),
  });
}

export function predictPlantPhoto(
  accessToken: string,
  file: Blob,
  filename: string,
  plantFilter?: string
): Promise<PredictResponse> {
  const formData = new FormData();
  formData.append("file", file, filename);
  if (plantFilter) {
    formData.append("plant_filter", plantFilter);
  }
  return apiFetch<PredictResponse>("/api/v1/predict", {
    method: "POST",
    headers: { Authorization: `Bearer ${accessToken}` },
    body: formData,
  });
}
