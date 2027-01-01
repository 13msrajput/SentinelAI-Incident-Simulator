import { useRef, useState, type FormEvent, type ReactNode } from "react";
import { Eye, EyeOff } from "lucide-react";
import { AccessError } from "../../services/identity";

export function message(error: unknown) {
  if (error instanceof AccessError) {
    if (error.status === 429)
      return "Too many requests. Wait one minute and try again.";
    if (error.status === 409)
      return "This change conflicts with the current membership or workspace limit.";
    if (error.status === 401) return "Your session has expired. Sign in again.";
    if (error.status === 403 || error.status === 404)
      return "You do not have access to this operation.";
    if (error.status === 422) return "Check the values and try again.";
  }
  return "The service could not complete this request. Try again.";
}
export function Field({
  name,
  label,
  type = "text",
  auto,
  min,
  max = 80,
  hint,
  defaultValue,
  required = true,
}: {
  name: string;
  label: string;
  type?: "text" | "email" | "password";
  auto?: string;
  min?: number;
  max?: number;
  hint?: string;
  defaultValue?: string;
  required?: boolean;
}) {
  const [visible, show] = useState(false);
  return (
    <div className="id-field">
      <label htmlFor={name}>{label}</label>
      <div className="id-input">
        <input
          id={name}
          name={name}
          type={visible ? "text" : type}
          autoComplete={auto}
          minLength={min}
          maxLength={max}
          required={required}
          defaultValue={defaultValue}
          spellCheck={type === "text"}
          aria-describedby={hint ? name + "-help" : undefined}
        />
        {type === "password" && (
          <button
            type="button"
            aria-label={(visible ? "Hide " : "Show ") + label.toLowerCase()}
            aria-pressed={visible}
            onClick={() => show(!visible)}
          >
            {visible ? <EyeOff size={17} /> : <Eye size={17} />}
          </button>
        )}
      </div>
      {hint && <small id={name + "-help"}>{hint}</small>}
    </div>
  );
}
export class FormIssue extends Error {}
export function passwordUpdateIssue(
  code: string | undefined,
  fallback: string,
) {
  return new FormIssue(
    code === "same_password"
      ? "Your new password must differ from your current password."
      : fallback,
  );
}
export function Form({
  children,
  label,
  run,
  disabled = false,
}: {
  children?: ReactNode;
  label: string;
  run: (data: FormData) => Promise<string | void>;
  disabled?: boolean;
}) {
  const busy = useRef(false);
  const [pending, setPending] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const errorRef = useRef<HTMLParagraphElement>(null);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy.current || disabled) return;
    const data = new FormData(e.currentTarget);
    busy.current = true;
    setPending(true);
    setError("");
    setNotice("");
    try {
      const result = await run(data);
      if (result) setNotice(result);
    } catch (err) {
      setError(err instanceof FormIssue ? err.message : message(err));
      requestAnimationFrame(() => errorRef.current?.focus());
    } finally {
      busy.current = false;
      setPending(false);
    }
  }
  return (
    <form onSubmit={submit} aria-busy={pending} className="id-form">
      {children}
      {error && (
        <p className="id-alert" tabIndex={-1} ref={errorRef} role="alert">
          {error}
        </p>
      )}
      <button className="id-primary" disabled={pending || disabled}>
        {pending ? "Please wait…" : label}
      </button>
      {notice && <p role="status">{notice}</p>}
    </form>
  );
}
export const value = (data: FormData, key: string) =>
  String(data.get(key) ?? "");
