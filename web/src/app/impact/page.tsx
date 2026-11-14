"use client";

import { useCallback, useEffect, useState } from "react";
import { AuthGate } from "@/components/AuthGate";
import { ArrowRight, Heart, Spark } from "@/components/ui/Icon";
import { AppHeader, AppShell, Banner, EmptyState, PageHero, PillLink, SectionTitle, StatTile } from "@/components/ui/Shell";
import { ApiError, api } from "@/lib/api";
import type { Viewer } from "@/lib/amplify";
import type { ImpactNumbers } from "@/lib/surakshaTypes";

export default function ImpactPage() {
  return <AuthGate>{(viewer) => <Impact viewer={viewer} />}</AuthGate>;
}

function total(counts: Record<string, number>): number {
  return Object.values(counts).reduce((sum, n) => sum + n, 0);
}

function channels(counts: Record<string, number>): string {
  const parts = Object.entries(counts).map(([channel, n]) => `${n} ${channel}`);
  return parts.length ? parts.join(" · ") : "none";
}

/**
 * What Suraksha has actually done in the last 30 days, counted from its own records. Simulated
 * baseline days are excluded and dry-run messages are shown apart from ones that really went out.
 */
function Impact({ viewer }: { viewer: Viewer }) {
  const [numbers, setNumbers] = useState<ImpactNumbers | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setNumbers(await api<ImpactNumbers>("/suraksha/impact"));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load the impact numbers.");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const nothingYet = numbers !== null && numbers.live_days_recorded === 0 && numbers.falls_detected === 0;

  return (
    <AppShell>
      <AppHeader
        label="Impact"
        actions={
          <PillLink href={viewer.isParent ? "/parent" : "/home"} tone="accent">
            Back
            <ArrowRight size={13} />
          </PillLink>
        }
      />

      <PageHero
        tone="ok"
        icon={<Spark size={15} />}
        eyebrow={numbers ? `${numbers.from} → ${numbers.to}` : "Last 30 days"}
        title="What Suraksha actually did"
        lede="Every number here is counted from records Suraksha wrote while it was running. Simulated baseline days are not counted, and messages sent in dry-run mode are shown separately."
      />

      {error && (
        <Banner tone="alert">
          <span>{error}</span>
        </Banner>
      )}

      {nothingYet && (
        <section className="panel p-6">
          <EmptyState icon={<Heart size={22} />}>Nothing has been recorded yet. Numbers appear here as soon as Suraksha is in use.</EmptyState>
        </section>
      )}

      {numbers && !nothingYet && (
        <>
          <section className="panel p-6">
            <SectionTitle eyebrow="Everyday care" title="Check-ins and medicines" />
            <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <StatTile label="Days in use" value={String(numbers.live_days_recorded)} />
              <StatTile label="Check-ins" value={String(numbers.check_ins)} />
              <StatTile label="Reminders delivered" value={String(numbers.reminders_delivered)} />
              {numbers.medicine_adherence_pct !== undefined && (
                <StatTile
                  label="Medicine adherence"
                  value={numbers.medicine_adherence_pct === null ? "—" : `${numbers.medicine_adherence_pct}%`}
                  hint={`${numbers.medicine_doses_taken ?? 0} taken · ${numbers.medicine_doses_missed ?? 0} missed`}
                  tone="ok"
                />
              )}
            </div>
          </section>

          <section className="panel p-6">
            <SectionTitle eyebrow="When it mattered" title="Falls and family" />
            <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <StatTile label="Falls detected" value={String(numbers.falls_detected)} />
              <StatTile label="She was fine" value={String(numbers.falls_resolved_by_her)} hint="answered on her wrist" />
              <StatTile label="Family called in" value={String(numbers.falls_escalated_to_family)} />
              <StatTile
                label="Time to a family answer"
                value={numbers.median_minutes_to_family_answer === null ? "—" : `${numbers.median_minutes_to_family_answer} min`}
                hint={`median of ${numbers.escalations_accepted} accepted`}
              />
            </div>
          </section>

          <section className="panel p-6">
            <SectionTitle eyebrow="Reaching people" title="Messages and privacy" />
            <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <StatTile label="Sent" value={String(total(numbers.messages_sent))} hint={channels(numbers.messages_sent)} />
              <StatTile
                label="Dry run"
                value={String(total(numbers.messages_simulated))}
                hint={channels(numbers.messages_simulated)}
              />
              <StatTile label="Privacy rules she set" value={String(numbers.privacy_rules_active)} />
              <StatTile label="Things she asked it to remember" value={String(numbers.memories_kept)} />
            </div>
          </section>
        </>
      )}
    </AppShell>
  );
}
