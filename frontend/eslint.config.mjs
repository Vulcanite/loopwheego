import { defineConfig, globalIgnores } from "eslint/config"
import nextVitals from "eslint-config-next/core-web-vitals"
import nextTs from "eslint-config-next/typescript"

export default defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    rules: {
      // Existing effects hydrate from localStorage / GPS and sync refs for
      // map callbacks. The React Compiler plugin flags those patterns; leave
      // them until a dedicated pass, and fail CI on real hook mistakes instead.
      "react-hooks/set-state-in-effect": "off",
      "react-hooks/refs": "off",
    },
  },
  globalIgnores([
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
    "node_modules/**",
    "postcss.config.js",
  ]),
])
