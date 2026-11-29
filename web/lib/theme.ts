import { useEffect, useState } from "react";

export type Theme = "dark" | "light";

const THEME_KEY = "rag_theme";

export function getTheme(): Theme {
  if (typeof document === "undefined") return "dark";
  return document.documentElement.dataset.theme === "light" ? "light" : "dark";
}

export function setTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem(THEME_KEY, theme);
  window.dispatchEvent(new CustomEvent<Theme>("theme:change", { detail: theme }));
}

export function useTheme(): { theme: Theme; toggle: () => void } {
  const [theme, setCurrent] = useState<Theme>("dark");

  useEffect(() => {
    const update = () => setCurrent(getTheme());
    update();
    window.addEventListener("theme:change", update);
    window.addEventListener("storage", update);
    return () => {
      window.removeEventListener("theme:change", update);
      window.removeEventListener("storage", update);
    };
  }, []);

  return {
    theme,
    toggle: () => setTheme(theme === "dark" ? "light" : "dark"),
  };
}
