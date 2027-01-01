import { useEffect, useRef } from "react";
import { Link, useLocation } from "react-router";
import {
  Activity,
  ArrowLeft,
  Server,
  Database,
  Moon,
  Sun,
  Layers3,
} from "lucide-react";
import { useTheme } from "../../app/theme";
import { Public } from "./Public";
import { Account } from "./Account";
import "./identity.css";

const views: Record<string, [string, string]> = {
  login: ["Sign in", "Access your SentinelAI workspace."],
  signup: [
    "Create an account",
    "Register your email to set up a private workspace.",
  ],
  verify: [
    "Check your email",
    "Continue your account request from the verification email.",
  ],
  "forgot-password": [
    "Recover your account",
    "Enter your account email to request a password reset.",
  ],
  "reset-password": [
    "Reset your password",
    "Choose a new passphrase for your account.",
  ],
  callback: ["Verify account access", "Completing your secure sign-in."],
  expired: [
    "Session expired",
    "Sign in again to continue to your workspace. Reloading the page also ends this tab’s local session.",
  ],
  denied: [
    "Access denied",
    "Your current account does not have permission to open this page.",
  ],
  error: [
    "Link unavailable",
    "The email link could not complete this account request.",
  ],
  "signed-out": ["Signed out", "Your session in this tab has ended."],
  workspace: [
    "Workspace access",
    "Review your workspace and current permissions.",
  ],
  onboarding: [
    "Set up your workspace",
    "Create a private workspace or join one with an invitation.",
  ],
  profile: ["Profile", "Manage the name your workspace members see."],
  security: ["Account security", "Manage your password and active session."],
};
export default function Identity() {
  const location = useLocation(),
    { theme, toggle } = useTheme();
  const key = location.pathname.replace(/^\/auth\/?/, "");
  const page = Object.hasOwn(views, key) ? key : "error";
  const [title, description] = views[page]!;
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    document.title = title + " · SentinelAI";
    heading.current?.focus();
  }, [title]);
  const privatePage = [
    "workspace",
    "profile",
    "security",
    "onboarding",
  ].includes(page);
  return (
    <div className="identity">
      <a href="#identity-main" className="skip">
        Skip to content
      </a>
      <div className="id-bar">
        <Link to="/" className="brand" aria-label="SentinelAI home">
          <span className="mark">
            <Activity size={22} />
          </span>
          <span>
            Sentinel<span className="accent">AI</span>
          </span>
        </Link>
        <button
          className="icon-btn"
          onClick={toggle}
          aria-label={
            "Use " + (theme === "light" ? "dark" : "light") + " theme"
          }
        >
          {theme === "light" ? <Moon size={18} /> : <Sun size={18} />}
        </button>
      </div>
      <div className="id-layout">
        <aside className="id-aside" aria-label="Workspace guide">
          <div className="access-guide">
            <div className="id-schematic" aria-hidden="true">
              <svg
                viewBox="0 0 360 172"
                fill="none"
                stroke="currentColor"
                aria-hidden="true"
              >
                <path
                  d="M0 86H60M96 86H144Q164 86 164 66V48Q164 28 184 28H240M96 86H240M96 86H144Q164 86 164 106V124Q164 144 184 144H240M276 28H310Q326 28 326 44V128Q326 144 310 144H276M276 86H360"
                  strokeDasharray="4 4"
                />
                <path d="M0 86H60M96 86H240M276 86H360" strokeWidth="2" />
                {[28, 86, 144].map((y) => (
                  <rect
                    key={y}
                    x="240"
                    y={y - 18}
                    width="36"
                    height="36"
                    rx="7"
                    fill="var(--canvas)"
                  />
                ))}
                <rect
                  x="60"
                  y="68"
                  width="36"
                  height="36"
                  rx="7"
                  fill="var(--accent)"
                />
                <Activity x={68} y={76} size={20} color="var(--on-accent)" />
                <Server x={248} y={18} size={20} />
                <Database x={248} y={76} size={20} />
                <Layers3 x={248} y={134} size={20} />
              </svg>
            </div>
            <h2>
              {privatePage ? "Workspace access" : "Infrastructure operations"}
            </h2>
            <p>
              {privatePage
                ? "Your workspace role determines access to evidence and operational controls."
                : "Trace service dependencies, investigate incidents and verify simulator recovery."}
            </p>
          </div>
          <Link to="/">
            <ArrowLeft size={15} /> System health
          </Link>
        </aside>
        <main id="identity-main" className="id-main">
          <div className="id-content">
            <h1 ref={heading} tabIndex={-1}>
              {title}
            </h1>
            <p className="id-lead">{description}</p>
            {privatePage ? (
              <Account key={page} page={page} />
            ) : (
              <Public key={page} page={page} />
            )}
          </div>
        </main>
      </div>
    </div>
  );
}
