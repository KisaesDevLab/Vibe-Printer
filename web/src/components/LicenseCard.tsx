import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api } from "../api";

interface License {
  firm_name: string | null;
  key_id: string | null;
  source: "saved" | "file" | null;
  saved: boolean;
  problems: string[];
}

const PATH = "/v1/admin/license";

/**
 * The firm's name on the license key in use, or null. Undefined while the version knows no license
 * keys at all: the device answer then has no such field, and nothing about licenses shows.
 */
export function useLicensedTo(): string | null | undefined {
  const { data } = useQuery({
    queryKey: ["licensed-to"],
    queryFn: async () => ({
      name: (await api.get<{ licensed_to?: string | null }>("/v1/admin/device")).licensed_to,
    }),
  });
  return data?.name;
}

// A key is optional and only shows the firm's name at the foot of the menu. The server never sends the
// saved key back, so the box always starts empty.
export function LicenseCard() {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["license"], queryFn: () => api.get<License>(PATH) });
  const [key, setKey] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const file = useRef<HTMLInputElement>(null);

  const change = useMutation({
    mutationFn: (remove: boolean) =>
      remove ? api.del<License>(PATH) : api.put<License>(PATH, { key }),
    onMutate: () => {
      setMsg("");
      setError("");
    },
    onSuccess: (license, removed) => {
      qc.setQueryData(["license"], license);
      qc.invalidateQueries({ queryKey: ["licensed-to"] });
      setKey("");
      setMsg(removed ? "License key removed." : "License key saved.");
    },
    onError: (e: Error) => setError(e.message),
  });

  async function choose(chosen: File | undefined) {
    if (!chosen) return;
    setMsg("");
    setError("");
    if (chosen.size > 16 * 1024) {
      setError("This file is too big to be a license key.");
      return;
    }
    try {
      setKey((await chosen.text()).trim());
    } catch {
      setError("The file could not be read.");
    }
  }

  if (!data) return null;
  return (
    <div className="card" data-testid="license-card">
      <h3>License</h3>
      <p className="muted">
        A license key is optional in this version: it only shows your firm's name at the foot of the
        menu. No feature depends on it. If your firm has a key for any Vibe app, you can add it here.
        The key is checked on this machine and is never sent anywhere.
      </p>
      {data.firm_name && (
        <p data-testid="license-holder" style={{ overflowWrap: "anywhere" }}>
          Licensed to <strong>{data.firm_name}</strong>
          <br />
          Key <code>{data.key_id}</code>
          {data.source === "file" && ", from the key file on the server"}
        </p>
      )}
      {data.problems.map((p) => (
        <p key={p} className="muted">
          {p}
        </p>
      ))}
      <label htmlFor="license-key">License key</label>
      <textarea
        id="license-key"
        style={{ minHeight: 90 }}
        spellCheck={false}
        autoComplete="off"
        placeholder="VMF1."
        value={key}
        onChange={(e) => setKey(e.target.value)}
      />
      <input
        ref={file}
        type="file"
        accept=".vibekey,.vmf,.txt"
        hidden
        data-testid="license-file"
        onChange={(e) => {
          const chosen = e.target.files?.[0];
          e.target.value = "";
          void choose(chosen);
        }}
      />
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {msg && (
        <p className="muted" role="status">
          {msg}
        </p>
      )}
      <div className="row" style={{ marginTop: 12, flexWrap: "wrap" }}>
        <button disabled={change.isPending || !key.trim()} onClick={() => change.mutate(false)}>
          Save key
        </button>
        <button className="ghost" disabled={change.isPending} onClick={() => file.current?.click()}>
          Choose .vibekey file
        </button>
        {data.saved && (
          <button className="danger" disabled={change.isPending} onClick={() => change.mutate(true)}>
            Remove saved key
          </button>
        )}
      </div>
    </div>
  );
}
