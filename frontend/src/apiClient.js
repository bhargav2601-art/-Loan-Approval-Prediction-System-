export const API_BASE = import.meta.env.VITE_API_BASE || '';

const DEFAULT_TIMEOUT_MS = 15_000;
const MAX_DIAGNOSTIC_ENTRIES = 25;
const diagnosticHistory = [];
let unauthorizedHandler = null;
let csrfToken = null;

export function setCsrfToken(token) {
  csrfToken = typeof token === 'string' && token ? token : null;
}

export function clearCsrfToken() {
  csrfToken = null;
}

export class ApiError extends Error {
  constructor(message, { status = 0, code = null, requestId = null, payload = null, cause = undefined } = {}) {
    super(message, cause ? { cause } : undefined);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.payload = payload;
  }
}

export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = typeof handler === 'function' ? handler : null;
}

export function getRecentApiDiagnostics() {
  return structuredClone(diagnosticHistory);
}

function createRequestId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `ui_${crypto.randomUUID().replace(/-/g, '').slice(0, 12)}`;
  }
  return `ui_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
}

function recordDiagnostic(entry) {
  diagnosticHistory.push(entry);
  if (diagnosticHistory.length > MAX_DIAGNOSTIC_ENTRIES) {
    diagnosticHistory.shift();
  }
  if (import.meta.env.DEV && typeof window !== 'undefined') {
    window.__SMARTLOAN_DEBUG__ = {
      recentRequests: () => getRecentApiDiagnostics(),
    };
  }
}

function formatStatusFallback(status) {
  switch (status) {
    case 400:
      return 'Invalid request. Please check the entered values.';
    case 401:
      return 'Your session has expired or requires sign-in.';
    case 403:
      return 'Access Denied – You do not have permission for this action.';
    case 404:
      return 'The requested record or endpoint was not found.';
    case 409:
      return 'This action conflicts with an existing record.';
    case 422:
      return 'Validation failed. Please review your input values.';
    case 500:
    case 502:
    case 503:
      return 'Server error occurred. Please try again shortly.';
    default:
      return 'Something went wrong while communicating with the server.';
  }
}

export async function api(path, options = {}) {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, signal: userSignal, headers: customHeaders, ...fetchOptions } = options;
  const method = (fetchOptions.method || 'GET').toUpperCase();
  const clientRequestId = createRequestId();
  const startedAt = performance.now();

  const timeoutSignal = AbortSignal.timeout(timeoutMs);
  const signal = userSignal ? AbortSignal.any([userSignal, timeoutSignal]) : timeoutSignal;

  const requestHeaders = {
    'Content-Type': 'application/json',
    'X-Request-ID': clientRequestId,
    ...(customHeaders || {}),
  };
  if (csrfToken && ['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
    requestHeaders['X-CSRF-Token'] = csrfToken;
  }

  let response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      credentials: 'include',
      ...fetchOptions,
      method,
      signal,
      headers: requestHeaders,
    });
  } catch (err) {
    const durationMs = Math.round((performance.now() - startedAt) * 100) / 100;
    const isTimeout = err instanceof DOMException && err.name === 'TimeoutError';
    const message = isTimeout
      ? `Request timed out after ${Math.round(timeoutMs / 1000)}s.`
      : 'Network error: unable to reach the SmartLoan API server.';

    recordDiagnostic({
      timestamp: new Date().toISOString(),
      method,
      path,
      status: 0,
      durationMs,
      requestId: clientRequestId,
      ok: false,
      error: message,
    });
    if (import.meta.env.DEV) {
      console.error(`[SmartLoan API] ${method} ${path} FAILED`, { requestId: clientRequestId, durationMs, message });
    }
    throw new ApiError(message, { status: 0, requestId: clientRequestId, cause: err });
  }

  const durationMs = Math.round((performance.now() - startedAt) * 100) / 100;
  const serverRequestId = response.headers.get('X-Request-ID') || clientRequestId;

  let data = null;
  const contentType = response.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    data = await response.json().catch(() => null);
  } else {
    const text = await response.text().catch(() => '');
    data = text ? { raw: text } : null;
  }

  if (!response.ok) {
    const errorMessage = data?.error || formatStatusFallback(response.status);
    recordDiagnostic({
      timestamp: new Date().toISOString(),
      method,
      path,
      status: response.status,
      durationMs,
      requestId: serverRequestId,
      ok: false,
      error: errorMessage,
    });

    if (import.meta.env.DEV) {
      console.warn(`[SmartLoan API] ${method} ${path} -> ${response.status}`, {
        requestId: serverRequestId,
        durationMs,
        error: errorMessage,
      });
    }

    if (response.status === 401 && !path.includes('/login') && !path.includes('/verify_otp') && !path.includes('/change-password') && !path.includes('/recovery-questions') && !path.includes('/request-email-change') && unauthorizedHandler) {
      clearCsrfToken();
      unauthorizedHandler(serverRequestId);
    }

    throw new ApiError(errorMessage, {
      status: response.status,
      code: data?.code || null,
      requestId: serverRequestId,
      payload: data,
    });
  }

  recordDiagnostic({
    timestamp: new Date().toISOString(),
    method,
    path,
    status: response.status,
    durationMs,
    requestId: serverRequestId,
    ok: true,
  });

  if (import.meta.env.DEV) {
    console.debug(`[SmartLoan API] ${method} ${path} -> ${response.status} (${durationMs}ms)`, {
      requestId: serverRequestId,
    });
  }

  if (data && typeof data.csrf_token === 'string' && data.csrf_token) {
    setCsrfToken(data.csrf_token);
  }
  if (path === '/api/logout') {
    clearCsrfToken();
  }

  return data;
}
