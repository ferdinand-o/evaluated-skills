// Baustein für TypeScript und Svelte (Skill code-standards), ESLint Flat Config.
// Braucht: eslint, typescript-eslint, eslint-plugin-svelte. Die Zahlen sind Konvention des
// Regelkatalogs, nicht belegt. Was ESLint nicht zählt (Script-Teil einer Komponente,
// Kommentare, neue Unterdrückungen), prüft check_conventions.py.
import tseslint from "typescript-eslint";
import svelte from "eslint-plugin-svelte";

export default tseslint.config(
  ...tseslint.configs.recommendedTypeChecked,
  ...svelte.configs["flat/recommended"],
  {
    languageOptions: {
      parserOptions: { projectService: true, extraFileExtensions: [".svelte"] },
    },
    rules: {
      // FNC-01
      complexity: ["error", 10],
      "max-depth": ["error", 3],
      // FNC-03
      "max-params": ["error", 5],
      // ERR-01
      "no-empty": "error",
      "@typescript-eslint/no-floating-promises": "error",
      // STA-01
      "no-param-reassign": "error",
      // TYP-01
      "@typescript-eslint/no-explicit-any": "error",
      "@typescript-eslint/no-non-null-assertion": "error",
      "@typescript-eslint/ban-ts-comment": "error",
      // TYP-02
      "@typescript-eslint/switch-exhaustiveness-check": "error",
      // NAM-03
      "@typescript-eslint/no-magic-numbers": [
        "error",
        { ignore: [0, 1, -1], ignoreEnums: true, ignoreReadonlyClassProperties: true },
      ],
    },
  },
  {
    files: ["**/*.svelte"],
    languageOptions: { parserOptions: { parser: tseslint.parser } },
  },
  {
    files: ["**/*.test.ts", "**/*.spec.ts", "**/__tests__/**"],
    rules: { "@typescript-eslint/no-magic-numbers": "off" },
  },
);
