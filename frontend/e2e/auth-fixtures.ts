export const E2E_ADMIN = {
  email: "instance-admin@heym.example.com",
  password: "Playwright123",
};

// Keep the operator CLI and the Playwright backend on the same test configuration.
export const E2E_AUTH_ENV = {
  HEYM_ADMIN_EMAILS: E2E_ADMIN.email,
  SECRET_KEY: "e2e-test-secret-key-for-playwright-only",
  ENCRYPTION_KEY: "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
};
