import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    // Keep component tests honest: a test that leaves a pending request or a
    // stray timer should fail loudly rather than leak into the next file.
    // Integration tests drive long forms through a real router and MSW; the
    // default 5s is tight for the largest of them under parallel load.
    testTimeout: 20000,
    restoreMocks: true,
    clearMocks: true,
    coverage: {
      provider: "v8",
      reportsDirectory: "coverage",
      include: ["src/**/*.{ts,tsx}"],
      exclude: [
        "src/test/**",
        "src/api/schema.d.ts",
        // Type-only modules: they compile to nothing, so there is no code to cover.
        "src/api/types.ts",
        "src/main.tsx",
        "src/vite-env.d.ts",
        "**/*.test.{ts,tsx}",
      ],
      // CI enforces these (check-frontend runs `test:coverage`). They sit just
      // under what the suite reaches today, so coverage cannot slip unnoticed;
      // raise them as the gaps are closed.
      thresholds: {
        statements: 99,
        lines: 99,
        branches: 95,
        functions: 94,
      },
    },
  },
});
