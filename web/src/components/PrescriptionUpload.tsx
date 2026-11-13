"use client";

import { useCallback, useRef, useState } from "react";
import { Pill } from "@/components/ui/Icon";
import { ApiError, api } from "@/lib/api";
import type { Prescription } from "@/lib/surakshaTypes";
import { cn } from "@/lib/utils";

/** API Gateway accepts 10 MB per request, which base64 makes about 7 MB of file. */
const MAX_FILE_BYTES = 7 * 1024 * 1024;
const POLL_MS = 4000;
const POLL_LIMIT = 30;
const ACCEPTED = ["image/jpeg", "image/png", "image/tiff", "application/pdf"] as const;

function toBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
    reader.onerror = () => reject(reader.error ?? new Error("Could not read the file."));
    reader.readAsDataURL(file);
  });
}

const sleep = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

/**
 * Photograph or upload a prescription. Suraksha reads it (Amazon Textract + Comprehend Medical) and
 * proposes medicine reminders that only the parent can confirm. PDFs are read in the background; this
 * waits for them.
 */
export function PrescriptionUpload({
  title,
  hint,
  buttonLabel,
  readingLabel,
  onRead,
  className,
}: {
  title: string;
  hint: string;
  buttonLabel: string;
  readingLabel: string;
  onRead?: (prescription: Prescription) => void;
  className?: string;
}) {
  const input = useRef<HTMLInputElement | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const send = useCallback(
    async (file: File) => {
      if (!ACCEPTED.includes(file.type as (typeof ACCEPTED)[number])) {
        setMessage("Please choose a photo (JPEG or PNG) or a PDF.");
        return;
      }
      if (file.size > MAX_FILE_BYTES) {
        setMessage("That file is larger than 7 MB. A clear phone photo of the page is enough.");
        return;
      }
      setBusy(true);
      setMessage(null);
      try {
        let rx = await api<Prescription>("/suraksha/prescriptions", {
          method: "POST",
          json: { file_base64: await toBase64(file), mime_type: file.type },
        });
        for (let i = 0; rx.status === "processing" && i < POLL_LIMIT; i += 1) {
          await sleep(POLL_MS);
          rx = await api<Prescription>(`/suraksha/prescriptions/${rx.id}`);
        }
        if (rx.status === "pending_confirm") {
          setMessage(`Found ${rx.medicines?.length ?? 0} medicine(s). Waiting for her yes.`);
        } else if (rx.status === "empty") {
          setMessage("No medicines could be read clearly. Try a sharper photo in good light.");
        } else if (rx.status === "failed") {
          setMessage(rx.error ?? "The prescription could not be read.");
        } else if (rx.status === "processing") {
          setMessage("Still reading — the proposal will appear on her tablet when it is ready.");
        }
        onRead?.(rx);
      } catch (err) {
        setMessage(err instanceof ApiError ? err.message : "Could not send the prescription.");
      } finally {
        setBusy(false);
        if (input.current) input.current.value = "";
      }
    },
    [onRead],
  );

  return (
    <section className={cn("panel p-6", className)}>
      <p className="eyebrow m-0 flex items-center gap-2 text-ink-faint">
        <Pill size={15} />
        {title}
      </p>
      <p className="m-0 mt-3 text-sm leading-relaxed text-ink-soft">{hint}</p>
      <input
        ref={input}
        type="file"
        accept="image/*,application/pdf"
        capture="environment"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) void send(file);
        }}
      />
      <button type="button" className="btn btn-primary mt-4" disabled={busy} onClick={() => input.current?.click()}>
        <Pill size={18} />
        {busy ? readingLabel : buttonLabel}
      </button>
      {message && <p className="m-0 mt-3 text-sm text-ink">{message}</p>}
    </section>
  );
}
