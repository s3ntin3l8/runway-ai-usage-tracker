import js from '@eslint/js';
import globals from 'globals';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import tseslint from 'typescript-eslint';

export default tseslint.config(
  { ignores: ['dist', 'coverage', 'node_modules', 'playwright-report'] },
  {
    files: ['**/*.{ts,tsx}'],
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    languageOptions: {
      ecmaVersion: 2022,
      globals: globals.browser,
    },
    plugins: {
      'react-hooks': reactHooks,
      'react-refresh': reactRefresh,
    },
    rules: {
      ...reactHooks.configs.recommended.rules,
      'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],

      // One of the React Compiler's rules stays off: it flags a pattern this
      // codebase uses on purpose and documents, and turning it on properly
      // is a refactor of a dozen components rather than a lint fix.
      //
      // - `set-state-in-effect` (11 places): resetting state when a prop
      //   changes. The React Compiler wants it derived instead of stored;
      //   each of these is a deliberate "reset per open" or "reset when the
      //   selection changes", and the comment at the call says so.
      //
      // Track it in #1465.
      'react-hooks/set-state-in-effect': 'off',
    },
  },
  {
    // Enable typed linting for the promise rules in src. The remaining
    // rules from recommendedTypeChecked are tracked in #1467.
    files: ['src/**/*.{ts,tsx}'],
    languageOptions: {
      parserOptions: {
        projectService: true,
        tsconfigRootDir: import.meta.dirname,
      },
    },
    rules: {
      '@typescript-eslint/no-floating-promises': 'error',
      '@typescript-eslint/no-misused-promises': 'error',
    },
  },
  {
    // The scripts are plain Node, not the browser: they render the brand
    // rasters and take the screenshots. Without this they are enumerated by
    // `eslint .` and checked by no rule at all.
    files: ['**/*.mjs'],
    extends: [js.configs.recommended],
    languageOptions: {
      ecmaVersion: 2022,
      globals: globals.node,
    },
  },
  {
    // The test files use `any` for the shapes a mock returns, where the
    // point of the test is the call, not the type. The same convention the
    // Python side follows for `tests/*`. The Playwright specs are tests too.
    files: ['**/*.test.{ts,tsx}', '**/*.spec.{ts,tsx}', 'src/test/**'],
    rules: {
      '@typescript-eslint/no-explicit-any': 'off',
    },
  },
);
