import { useRef, useState } from "react";
import { getSecret } from "../api";

// Shows the shared secret this browser already holds (sessionStorage) plus copy-ready
// connection details. Nothing is fetched: the server never returns the secret.

const MASK = "•".repeat(24);

async function copyText(text: string): Promise<boolean> {
  // navigator.clipboard only exists in secure contexts; the LAN address is plain http.
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // fall through to the legacy path
    }
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  document.body.removeChild(ta);
  return ok;
}

function CopyRow({
  label,
  shown,
  value,
  multiline,
}: {
  label: string;
  shown: string;
  value: string;
  multiline?: boolean;
}) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const timer = useRef<number>();

  async function copy() {
    const ok = await copyText(value);
    setState(ok ? "copied" : "failed");
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setState("idle"), 2000);
  }

  return (
    <>
      <label>{label}</label>
      <div className="row" style={{ alignItems: "flex-start" }}>
        {multiline ? (
          <textarea readOnly value={shown} style={{ minHeight: 64 }} spellCheck={false} />
        ) : (
          <input
            readOnly
            value={shown}
            spellCheck={false}
            style={{ fontFamily: "ui-monospace, monospace" }}
          />
        )}
        <button className="ghost" onClick={copy} style={{ whiteSpace: "nowrap" }}>
          {state === "copied" ? "Copied" : state === "failed" ? "Copy failed" : "Copy"}
        </button>
      </div>
    </>
  );
}

export function AccessCard() {
  const [reveal, setReveal] = useState(false);
  const secret = getSecret() ?? "";
  const base = window.location.origin;
  const visible = reveal ? secret : MASK;
  const curl = (s: string) => `curl -s ${base}/v1/printers \\\n  -H "Authorization: Bearer ${s}"`;

  return (
    <div className="card">
      <h3>Access</h3>
      <p className="muted">
        Callers send the shared secret (<code>VIBE_PRINT_SECRET</code>) as a bearer token on every{" "}
        <code>/v1</code> request. Copy always copies the real value, even while it is hidden.
      </p>

      <CopyRow label="Base URL (the address you opened this page with)" shown={base} value={base} />
      <CopyRow label="Shared secret" shown={visible} value={secret} />
      <CopyRow
        label="Authorization header"
        shown={`Authorization: Bearer ${visible}`}
        value={`Authorization: Bearer ${secret}`}
      />
      <CopyRow
        label="Test call (lists printers and their ids; prints nothing)"
        shown={curl(visible)}
        value={curl(secret)}
        multiline
      />

      <div style={{ marginTop: 12 }}>
        <button className="ghost" onClick={() => setReveal((r) => !r)}>
          {reveal ? "Hide secret" : "Show secret"}
        </button>
      </div>

      <p className="muted">
        The secret is held only in this browser tab's sessionStorage. To rotate it, change{" "}
        <code>VIBE_PRINT_SECRET</code> on the appliance and restart; rotating breaks existing
        clients.
      </p>
    </div>
  );
}
