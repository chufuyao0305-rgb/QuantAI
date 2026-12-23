// Copyright 2026 Tauric Research
// SPDX-License-Identifier: Apache-2.0
/** The terminal's theme for every view, decided once at startup (plain unless the app sets one). */
import { createContext, useContext } from "react";
import { plainTheme, rolesOf } from "./theme.js";
export const ThemeContext = createContext(plainTheme);
export function useTheme() {
    return useContext(ThemeContext);
}
/** The theme's roles: what components style text by (see theme.ts). */
export function useRoles() {
    return rolesOf(useContext(ThemeContext));
}
//# sourceMappingURL=theme-context.js.map