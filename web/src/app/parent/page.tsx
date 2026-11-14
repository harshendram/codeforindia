"use client";

import { AnimatePresence, motion } from "framer-motion";
import { useCallback, useEffect, useRef, useState } from "react";
import { AuthGate } from "@/components/AuthGate";
import { PrescriptionUpload } from "@/components/PrescriptionUpload";
import { ShieldGlyph } from "@/components/landing/BrandMark";
import { Check, Cross, Eye, Mic, Speaker, Watch, MESSAGE_ICONS } from "@/components/ui/Icon";
import { AppHeader, AppShell, Banner, PillLink } from "@/components/ui/Shell";
import { useSurakshaState } from "@/hooks/useSurakshaState";
import { useProactive } from "@/hooks/useProactive";
import { api } from "@/lib/api";
import type { MedicineDue, Prescription, ProactiveMessage, SurakshaLanguage } from "@/lib/surakshaTypes";
import { t, type StringKey } from "@/lib/i18n";
import { QUICK_ANSWERS } from "@/lib/quickAnswers";
import { enablePush, pushStatus } from "@/lib/push";
import { startWavRecorder, type WavRecorder } from "@/lib/recordWav";
import { cn } from "@/lib/utils";

const MAX_CLIP_MS = 10_000;

export default function ParentPage() {
  return <AuthGate>{() => <Companion />}</AuthGate>;
}

function Companion() {
  const { state, connected, lastError, lastSay, lastTts, setLastTts, lastSttEmpty, busy, send, refresh } = useSurakshaState({
    speak: true,
  });
  const lang: SurakshaLanguage = state.language ?? "hi-IN";
  // She may be talking to her watch instead; this screen follows that conversation as it happens.
  const watchLive = state.watch_live === true;
  // Her day in one line, from what actually happened today rather than a stored description of her.
  const todayLine = [
    state.today?.wake_detected_at
      ? lang === "hi-IN"
        ? `उठीं ${state.today.wake_detected_at}`
        : `Up at ${state.today.wake_detected_at}`
      : null,
    state.today?.reminders_done
      ? lang === "hi-IN"
        ? `${state.today.reminders_done} दवाएँ हो गईं`
        : `${state.today.reminders_done} reminders done`
      : null,
    lang === "hi-IN" ? "आपकी अपनी बातचीत" : "Your own conversation",
  ]
    .filter(Boolean)
    .join(" · ");
  const [unlocked, setUnlocked] = useState(false);
  const [blockedAudio, setBlockedAudio] = useState<string | null>(null);
  // The last thing Suraksha said out loud, kept so she can hear it again — the same reason the
  // watch keeps a transcript: a small speaker, a noisy room, and she missed it.
  const [lastHeard, setLastHeard] = useState<string | null>(null);
  const [recording, setRecording] = useState(false);
  const [micError, setMicError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const recRef = useRef<WavRecorder | null>(null);
  const stopTimer = useRef<number | undefined>(undefined);
  const endRef = useRef<HTMLDivElement | null>(null);

  const play = useCallback((src: string) => {
    const el = audioRef.current ?? new Audio();
    audioRef.current = el;
    setLastHeard(src);
    el.src = src;
    el.play().then(
      () => setBlockedAudio(null),
      () => setBlockedAudio(src),
    );
  }, []);

  const chime = useCallback(() => {
    try {
      const ctx = new AudioContext();
      [660, 880].forEach((freq, i) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.frequency.value = freq;
        gain.gain.setValueAtTime(0.0001, ctx.currentTime + i * 0.18);
        gain.gain.exponentialRampToValueAtTime(0.14, ctx.currentTime + i * 0.18 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + i * 0.18 + 0.4);
        osc.connect(gain).connect(ctx.destination);
        osc.start(ctx.currentTime + i * 0.18);
        osc.stop(ctx.currentTime + i * 0.18 + 0.45);
      });
    } catch {
      /* no audio context */
    }
  }, []);

  const { messages, dismiss } = useProactive(
    useCallback(
      (msg: ProactiveMessage) => {
        chime();
        void refresh();
        const language = (msg.data?.language as SurakshaLanguage | undefined) ?? lang;
        void api<{ audio_base64: string; mime_type: string }>("/suraksha/tts", {
          method: "POST",
          json: { text: msg.body, language },
        })
          .then((tts) => play(`data:${tts.mime_type};base64,${tts.audio_base64}`))
          .catch(() => undefined);
      },
      [chime, lang, play, refresh],
    ),
  );

  useEffect(() => {
    if (!lastTts?.audio_base64) return;
    play(`data:${lastTts.mime_type};base64,${lastTts.audio_base64}`);
    setLastTts(null);
  }, [lastTts, play, setLastTts]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [state.transcript.length, lastSay, messages.length]);

  useEffect(() => {
    if (lastSttEmpty) setMicError(t("notHeard", lang));
  }, [lastSttEmpty, lang]);

  const unlock = async () => {
    setUnlocked(true);
    if ((await pushStatus()) === "prompt") await enablePush().catch(() => undefined);
  };

  const stopRecording = useCallback(async () => {
    window.clearTimeout(stopTimer.current);
    const rec = recRef.current;
    recRef.current = null;
    setRecording(false);
    if (!rec) return;
    try {
      const clip = await rec.stop();
      await send({ type: "parent_audio", audio_base64: clip.audio_base64, mime_type: clip.mime_type });
    } catch {
      setMicError(t("notHeard", lang));
    }
  }, [lang, send]);

  const toggleMic = async () => {
    setMicError(null);
    if (recording) return stopRecording();
    try {
      recRef.current = await startWavRecorder();
      setRecording(true);
      stopTimer.current = window.setTimeout(() => void stopRecording(), MAX_CLIP_MS);
    } catch {
      setMicError(t("micBlocked", lang));
    }
  };

  const answerNeighbour = async (msg: ProactiveMessage, confirm: boolean) => {
    await api(`/suraksha/escalations/${msg.data?.esc_id}/neighbour`, {
      method: "POST",
      json: { decision: confirm ? "confirm" : "deny" },
    }).catch(() => undefined);
    await dismiss(msg.id);
    await refresh();
  };

  if (!unlocked) {
    return (
      <AppShell width="narrow" className="items-center justify-center text-center">
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.7, ease: [0.22, 1, 0.36, 1] }}
          className="flex flex-col items-center gap-7"
        >
          <span className="text-alert">
            <ShieldGlyph size={56} />
          </span>
          <div>
            <p className="eyebrow m-0 text-ink-faint">{t("goodMorning", lang)}</p>
            <h1 className="display m-0 mt-3 text-[clamp(2.4rem,9vw,3.4rem)] text-ink">{state.parent_name}</h1>
          </div>
          <button
            type="button"
            className="btn btn-primary btn-lg"
            onClick={() => void unlock()}
          >
            {t("startSuraksha", lang)}
          </button>
          <p className="m-0 max-w-[26ch] text-[1.02rem] leading-relaxed text-ink-soft">{t("startHint", lang)}</p>
        </motion.div>
      </AppShell>
    );
  }

  return (
    <AppShell width="narrow">
      <AppHeader
        label={`${state.parent_name} · Suraksha`}
        live={connected}
        liveText={["Suraksha is here", "Reconnecting…"]}
        actions={
          <PillLink href="/parent/privacy">
            <Eye size={13} />
            {t("privacy", lang)}
          </PillLink>
        }
      />

      {(lastError || micError) && (
        <Banner tone="alert">
          <span className="text-[1.02rem] leading-snug">{micError || lastError}</span>
        </Banner>
      )}

      {(blockedAudio || lastHeard) && (
        <button
          type="button"
          className="btn btn-primary btn-block"
          onClick={() => play(blockedAudio ?? lastHeard!)}
        >
          <Speaker size={18} />
          {t("hearAgain", lang)}
        </button>
      )}

      <AnimatePresence initial={false}>
        {messages
          .filter((msg) => msg.kind !== "prescription")
          .map((msg) => (
          <MessageCard
            key={msg.id}
            msg={msg}
            lang={lang}
            onDismiss={() => void dismiss(msg.id)}
            onOkay={async () => {
              await send({ type: "im_okay" });
              await dismiss(msg.id);
            }}
            onNeighbour={(yes) => void answerNeighbour(msg, yes)}
          />
          ))}

      </AnimatePresence>

      {state.pending_prescription && (
        <PrescriptionProposal
          lang={lang}
          prescription={state.pending_prescription}
          onAnswer={async (yes) => {
            await api(`/suraksha/parent/prescriptions/${state.pending_prescription!.id}/confirm`, {
              method: "POST",
              json: { yes },
            }).catch(() => undefined);
            await refresh();
          }}
        />
      )}

      <MedicinesToday
        lang={lang}
        due={state.medicines_due ?? []}
        onTaken={async (id) => {
          await api(`/suraksha/parent/reminders/${id}/taken`, { method: "POST" }).catch(() => undefined);
          await refresh();
        }}
      />

      <PrescriptionUpload
        title={t("prescription", lang)}
        hint={t("prescriptionHint", lang)}
        buttonLabel={t("addPrescription", lang)}
        readingLabel={t("reading", lang)}
        onRead={() => void refresh()}
      />

      <section className="panel flex min-h-[38vh] flex-1 flex-col overflow-hidden p-0">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line/70 px-5 py-4">
          <div>
            <p className="eyebrow m-0 text-ink-faint">{state.parent_name}</p>
            <p className="m-0 mt-1 text-[1.05rem] text-ink-soft">{todayLine}</p>
          </div>
          {/* Whose turn it is, and — when she is on her wrist instead — that this screen follows it. */}
          <span
            className={cn(
              "rounded-full px-4 py-2 text-[0.82rem] font-semibold uppercase tracking-[0.08em]",
              watchLive ? "bg-alert/10 text-alert" : "bg-ink/[0.06] text-ink-soft",
            )}
          >
            {watchLive ? (
              <span className="flex items-center gap-2">
                <Watch size={14} />
                {t("watchLive", lang)}
              </span>
            ) : (
              t("yourTurn", lang)
            )}
          </span>
        </header>

        <div className="thin-scroll flex flex-1 flex-col gap-4 overflow-auto px-5 py-4">
          {state.transcript.length === 0 && (
            <p className="m-0 my-auto text-center text-[1.05rem] text-ink-faint">
              {lang === "hi-IN" ? "जो मन में हो, कहिए।" : "Say whatever's on your mind."}
            </p>
          )}
          {state.transcript.map((turn, i) => {
            const isAlly = turn.speaker !== "parent";
            return (
              <motion.div
                key={`${turn.at}-${i}`}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.35 }}
                className={cn("flex flex-col gap-1", isAlly ? "items-start" : "items-end")}
              >
                {/* Who is speaking, named — she should never have to work it out from which side it sits on. */}
                <span className="px-1 text-[0.72rem] font-semibold uppercase tracking-[0.14em] text-ink-faint">
                  {isAlly ? "Suraksha" : state.parent_name}
                </span>
                <span
                  className={cn(
                    "bubble max-w-[86%] text-[1.28rem] leading-snug",
                    isAlly ? "bubble-ai" : "bubble-user",
                  )}
                >
                  {turn.text}
                </span>
                {turn.on_watch && (
                  <span className="flex items-center gap-1.5 px-1 text-[0.78rem] text-ink-faint">
                    <Watch size={12} />
                    {t("onWatch", lang)}
                  </span>
                )}
              </motion.div>
            );
          })}
          {busy && (
            <span className="flex items-center gap-2 self-start px-1 text-[1rem] text-ink-faint">
              <Dots /> {t("thinking", lang)}
            </span>
          )}
          <div ref={endRef} />
        </div>

        {/* A tap is as good as a sentence on the days she does not feel like talking. */}
        <div className="flex flex-wrap gap-2 border-t border-line/70 bg-ink/[0.03] px-5 py-4">
          {QUICK_ANSWERS.map((answer) => (
            <button
              key={answer.id}
              type="button"
              className="chip chip-say"
              disabled={busy}
              onClick={() => void send({ type: "parent_text", text: answer.text[lang] })}
            >
              {answer.text[lang]}
            </button>
          ))}
        </div>

        <form
          className="flex items-center gap-2 border-t border-line/70 px-5 py-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (!text.trim()) return;
            void send({ type: "parent_text", text: text.trim() });
            setText("");
          }}
        >
          <input
            className="field field-lg flex-1"
            placeholder={t("typeInstead", lang)}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          {text.trim() ? (
            <button type="submit" className="btn btn-ghost" disabled={busy}>
              {t("send", lang)}
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void toggleMic()}
              disabled={busy && !recording}
              className={cn("btn shrink-0 gap-2", recording ? "btn-alert" : "btn-primary")}
            >
              <Mic size={20} />
              {recording ? t("listening", lang) : t("talk", lang)}
            </button>
          )}
        </form>
      </section>
    </AppShell>
  );
}

function Dots() {
  return (
    <span className="flex gap-1">
      {[0, 1, 2].map((i) => (
        <motion.span
          key={i}
          className="h-1.5 w-1.5 rounded-full bg-ink-faint"
          animate={{ opacity: [0.25, 1, 0.25] }}
          transition={{ duration: 1.1, repeat: Infinity, delay: i * 0.18 }}
        />
      ))}
    </span>
  );
}

function BigButton({
  children,
  onClick,
  tone,
  icon,
}: {
  children: React.ReactNode;
  onClick: () => void;
  tone: "primary" | "quiet";
  icon?: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "btn flex-1",
        tone === "primary" ? "btn-primary" : "btn-ghost",
      )}
    >
      {icon}
      {children}
    </button>
  );
}

function MessageCard({
  msg,
  lang,
  onDismiss,
  onOkay,
  onNeighbour,
}: {
  msg: ProactiveMessage;
  lang: SurakshaLanguage;
  onDismiss: () => void;
  onOkay: () => void;
  onNeighbour: (yes: boolean) => void;
}) {
  const Icon = MESSAGE_ICONS[msg.kind] ?? MESSAGE_ICONS.family_update;
  const labels: Partial<Record<ProactiveMessage["kind"], StringKey>> = {
    morning: "goodMorning",
    evening: "goodEvening",
    reminder: "reminder",
    medicine_check: "medicineCheck",
    investigation: "checkingIn",
    neighbour_question: "question",
    family_note: "noteFromFamily",
  };
  const label = t(labels[msg.kind] ?? "update", lang);
  const asking = msg.kind === "investigation" || msg.kind === "neighbour_question";
  const isDose = msg.kind === "reminder" || msg.kind === "medicine_check";
  return (
    <motion.section
      layout
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, x: 24 }}
      transition={{ duration: 0.45, ease: [0.22, 1, 0.36, 1] }}
      className={cn("panel p-5", asking ? "border-warn/45 bg-warn-wash" : "")}
      aria-live="polite"
    >
      <p className={cn("eyebrow m-0 flex items-center gap-2", asking ? "text-warn" : "text-ink-faint")}>
        <Icon size={15} />
        {label}
      </p>
      <p className="m-0 mt-3 text-[1.5rem] leading-snug text-ink">{msg.body}</p>
      <div className="mt-5 flex gap-3">
        {msg.kind === "investigation" && (
          <BigButton tone="primary" onClick={onOkay} icon={<Check size={20} />}>
            {t("imOkay", lang)}
          </BigButton>
        )}
        {msg.kind === "neighbour_question" ? (
          <>
            <BigButton tone="primary" onClick={() => onNeighbour(true)} icon={<Check size={20} />}>
              {t("yes", lang)}
            </BigButton>
            <BigButton tone="quiet" onClick={() => onNeighbour(false)} icon={<Cross size={20} />}>
              {t("no", lang)}
            </BigButton>
          </>
        ) : (
          <BigButton tone={isDose ? "primary" : "quiet"} onClick={onDismiss} icon={isDose ? <Check size={20} /> : undefined}>
            {isDose ? t("taken", lang) : t("okay", lang)}
          </BigButton>
        )}
      </div>
    </motion.section>
  );
}

/** The medicines Suraksha read from a prescription, waiting for her yes before any reminder exists. */
function PrescriptionProposal({
  lang,
  prescription,
  onAnswer,
}: {
  lang: SurakshaLanguage;
  prescription: Prescription;
  onAnswer: (yes: boolean) => Promise<void>;
}) {
  const [saving, setSaving] = useState(false);
  const answer = async (yes: boolean) => {
    setSaving(true);
    try {
      await onAnswer(yes);
    } finally {
      setSaving(false);
    }
  };
  return (
    <section className="panel border-warn/45 bg-warn-wash p-5" aria-live="polite">
      <p className="eyebrow m-0 text-warn">
        {t("prescription", lang)}
        {prescription.submitted_by_name && prescription.submitted_by !== "parent" ? ` · ${prescription.submitted_by_name}` : ""}
      </p>
      <ul className="m-0 mt-3 flex list-none flex-col gap-2 p-0">
        {(prescription.medicines ?? []).map((medicine) => (
          <li key={medicine.name} className="text-[1.25rem] leading-snug text-ink">
            <strong className="font-semibold">{medicine.name}</strong>
            {medicine.strength && <span className="ml-2 text-ink-soft">{medicine.strength}</span>}
            <span className="ml-2 text-[1rem] text-ink-faint">
              {medicine.as_needed
                ? t("asNeeded", lang)
                : medicine.times.length
                  ? medicine.times.join(" · ")
                  : t("timeToSet", lang)}
            </span>
          </li>
        ))}
      </ul>
      <div className="mt-5 flex gap-3">
        <BigButton tone="primary" onClick={() => void answer(true)} icon={<Check size={20} />}>
          {saving ? t("thinking", lang) : t("setReminders", lang)}
        </BigButton>
        <BigButton tone="quiet" onClick={() => void answer(false)} icon={<Cross size={20} />}>
          {t("notNow", lang)}
        </BigButton>
      </div>
    </section>
  );
}

/** Today's medicines she has not confirmed yet, each with one large "Taken" button. */
function MedicinesToday({
  lang,
  due,
  onTaken,
}: {
  lang: SurakshaLanguage;
  due: MedicineDue[];
  onTaken: (id: string) => Promise<void>;
}) {
  const [saving, setSaving] = useState<string | null>(null);
  if (due.length === 0) return null;
  return (
    <section className="panel p-5" aria-label={t("todaysMedicines", lang)}>
      <p className="eyebrow m-0 text-ink-faint">{t("todaysMedicines", lang)}</p>
      <ul className="m-0 mt-3 flex list-none flex-col gap-3 p-0">
        {due.map((medicine) => (
          <li key={medicine.id} className="flex items-center justify-between gap-3">
            <span className="text-[1.3rem] leading-snug text-ink">
              {medicine.name}
              {medicine.time && <span className="ml-2 text-[1rem] text-ink-faint">{medicine.time}</span>}
            </span>
            <button
              type="button"
              className="btn btn-primary shrink-0"
              disabled={saving === medicine.id}
              onClick={async () => {
                setSaving(medicine.id);
                try {
                  await onTaken(medicine.id);
                } finally {
                  setSaving(null);
                }
              }}
            >
              <Check size={18} />
              {t("taken", lang)}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
