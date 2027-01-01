// Admission is per direct peer in the native worker. Share only a deadline
// across mounted consoles. Never send a session, workspace or pending action.
let until = 0;
let channel: BroadcastChannel | undefined;
const listeners = new Set<() => void>();
function observe(deadline: unknown) {
  const now = Date.now();
  if (
    typeof deadline !== "number" ||
    !Number.isSafeInteger(deadline) ||
    deadline <= Math.max(until, now) ||
    deadline > now + 60000
  )
    return;
  until = deadline;
  for (const listen of listeners) listen();
}
export function rateLimited(header: string | null) {
  const seconds =
    header && /^(?:[1-9]|[1-5]\d|60)$/.test(header) ? Number(header) : 60;
  observe(Date.now() + seconds * 1000);
  channel?.postMessage(until);
}
export const deadline = () => until;
export function subscribe(listen: () => void) {
  if (!channel && typeof BroadcastChannel !== "undefined") {
    channel = new BroadcastChannel("sentinel-native-admission");
    channel.onmessage = (event) => observe(event.data);
  }
  listeners.add(listen);
  return () => {
    listeners.delete(listen);
    if (listeners.size === 0) {
      channel?.close();
      channel = undefined;
    }
  };
}
