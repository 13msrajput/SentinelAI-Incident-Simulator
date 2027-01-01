import { useEffect, useState } from "react";
function initialTheme() {
  try {
    const value = localStorage.getItem("sentinel-theme");
    if (value === "dark" || value === "light") return value;
  } catch {
    /* Browser storage can be disabled. */
  }
  return matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}
export function useTheme() {
  const [theme, setTheme] = useState(initialTheme);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("sentinel-theme", theme);
    } catch {
      /* Session-only theme. */
    }
  }, [theme]);
  return {
    theme,
    toggle: () => setTheme(theme === "light" ? "dark" : "light"),
  };
}
