// Backend connection settings.
//
// Version B is served by the same FastAPI process that serves the API (it is
// mounted under /v2/ by the existing StaticFiles mount), so the same origin is
// the right default and it keeps working on any host or port. The hardcoded
// address is only the fallback for opening the file directly off disk.
//
// The API is deliberately public (README "Security Notes"), so there is no key.
const CONFIG = {
  API_BASE:
    window.location.protocol.startsWith('http')
      ? window.location.origin
      : 'http://127.0.0.1:8000',
};

// Kept so callers can still await it; nothing needs fetching before a request.
CONFIG.ready = Promise.resolve();
