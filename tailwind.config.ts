import type { Config } from "tailwindcss";

const rgb = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

const config: Config = {
  darkMode: ["class"],
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    container: {
      center: true,
      padding: "1rem",
      screens: { "2xl": "1360px" },
    },
    extend: {
      colors: {
        background: rgb("background"),
        surface: {
          DEFAULT: rgb("surface"),
          elevated: rgb("surface-elevated"),
        },
        foreground: {
          DEFAULT: rgb("foreground"),
          secondary: rgb("foreground-secondary"),
        },
        muted: {
          DEFAULT: rgb("muted"),
          hover: rgb("muted-hover"),
          foreground: rgb("muted-foreground"),
        },
        border: {
          DEFAULT: rgb("border"),
          strong: rgb("border-strong"),
        },
        input: rgb("input"),
        ring: rgb("ring"),
        primary: {
          DEFAULT: rgb("primary"),
          hover: rgb("primary-hover"),
          foreground: rgb("primary-foreground"),
          soft: rgb("primary-soft"),
          "soft-hover": rgb("primary-soft-hover"),
          text: rgb("primary-text"),
        },
        success: {
          DEFAULT: rgb("success"),
          soft: rgb("success-soft"),
          text: rgb("success-text"),
        },
        danger: {
          DEFAULT: rgb("danger"),
          soft: rgb("danger-soft"),
          text: rgb("danger-text"),
        },
        warning: {
          DEFAULT: rgb("warning"),
          soft: rgb("warning-soft"),
          text: rgb("warning-text"),
        },
        brand: {
          DEFAULT: rgb("brand"),
          foreground: rgb("brand-foreground"),
        },
        showcase: rgb("showcase"),
      },
      fontFamily: {
        sans: ["var(--font-sans)", "system-ui", "sans-serif"],
        display: ["var(--font-display)", "var(--font-sans)", "sans-serif"],
      },
      borderRadius: {
        xl: "0.875rem",
        "2xl": "1.125rem",
        "3xl": "1.5rem",
      },
      boxShadow: {
        card: "var(--shadow-card)",
        lift: "var(--shadow-lift)",
        soft: "var(--shadow-soft)",
      },
      keyframes: {
        "fade-up": {
          from: { opacity: "0", transform: "translateY(6px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
        "fade-in": { from: { opacity: "0" }, to: { opacity: "1" } },
        "scale-in": {
          from: { opacity: "0", transform: "scale(0.97)" },
          to: { opacity: "1", transform: "scale(1)" },
        },
        shimmer: {
          "100%": { transform: "translateX(100%)" },
        },
        "slide-up": {
          from: { transform: "translateY(100%)" },
          to: { transform: "translateY(0)" },
        },
        blinking: {
          "0%, 100%": { opacity: "1" },
          "50%": { opacity: "0.2" },
        },
      },
      animation: {
        "fade-up": "fade-up 0.25s ease-out both",
        "fade-in": "fade-in 0.2s ease-out both",
        "scale-in": "scale-in 0.18s ease-out both",
        shimmer: "shimmer 1.6s infinite",
        "slide-up": "slide-up 0.25s ease-out both",
        blinking: "blinking 1s ease-in-out infinite",
      },
    },
  },
  plugins: [require("tailwindcss-animate")],
};

export default config;
