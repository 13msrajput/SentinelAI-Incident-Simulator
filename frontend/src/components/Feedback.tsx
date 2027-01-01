import {
  CheckCircle2,
  CircleAlert,
  CircleDashed,
  CircleOff,
  Inbox,
} from "lucide-react";
import { Component, type ReactNode } from "react";
import type { ProbeResult } from "../services/probes";

export class ViewBoundary extends Component<
  { children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (this.state.failed) {
      return (
        <section className="panel empty" role="alert">
          <h2>This view could not be displayed</h2>
          <button
            className="back-button"
            onClick={() => this.setState({ failed: false })}
          >
            Retry view
          </button>
        </section>
      );
    }
    return this.props.children;
  }
}

const indicators = {
  passed: { Icon: CheckCircle2, label: "Passed" },
  failed: { Icon: CircleAlert, label: "Failed" },
  unavailable: { Icon: CircleOff, label: "Unavailable" },
  pending: { Icon: CircleDashed, label: "Checking" },
};

export function Indicator({
  state = "pending",
}: {
  state?: ProbeResult["state"] | "pending";
}) {
  const { Icon, label } = indicators[state];
  return (
    <span className={"indicator " + (state || "pending")}>
      <Icon size={15} />
      {label}
    </span>
  );
}
export function Empty({
  title,
  children,
}: {
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty">
      <Inbox size={24} />
      <strong>{title}</strong>
      {children && <p>{children}</p>}
    </div>
  );
}
