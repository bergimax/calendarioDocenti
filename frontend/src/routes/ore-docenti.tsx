import { createFileRoute } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { AppShell } from "@/components/AppShell";
import { Badge } from "@/components/ui-kit";
import { ErrorState, LoadingState, Panel } from "@/components/States";
import { api } from "@/lib/api";
import type { OreDocenti, OreDocenteRiga, OreSettimana } from "@/lib/types";

export const Route = createFileRoute("/ore-docenti")({
  head: () => ({
    meta: [
      { title: "Ore docenti · Orario scolastico" },
      {
        name: "description",
        content: "Ore fatte, residuo, andamento nelle settimane e ore a settimana necessarie per ogni docente.",
      },
      { property: "og:title", content: "Ore docenti · Orario scolastico" },
      { property: "og:description", content: "Come sta andando il monte ore di ogni docente." },
    ],
  }),
  component: OreDocentiPage,
});

const STATO: Record<string, { label: string; tone: "neutral" | "ok" | "warn" | "conflict" | "brand" }> = {
  NON_RAGGIUNGIBILE: { label: "Non raggiungibile", tone: "conflict" },
  IN_RITARDO: { label: "In ritardo", tone: "warn" },
  IN_ANTICIPO: { label: "In anticipo", tone: "warn" },
  IN_LINEA: { label: "In linea", tone: "ok" },
  COMPLETATO: { label: "Completato", tone: "neutral" },
};

const PROBLEMI = new Set(["NON_RAGGIUNGIBILE", "IN_RITARDO", "IN_ANTICIPO"]);

function OreDocentiPage() {
  const [soloProblemi, setSoloProblemi] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const ore = useQuery({
    queryKey: ["ore-docenti"],
    queryFn: () => api<OreDocenti>("/api/docenti/ore"),
    retry: false,
  });

  const rows = (ore.data?.docenti ?? []).filter((d) => !soloProblemi || PROBLEMI.has(d.stato));
  const current = ore.data?.docenti.find((d) => d.docente_id === selected) ?? null;

  return (
    <AppShell
      title="Ore docenti"
      subtitle={
        ore.data
          ? `${ore.data.settimane_utili} settimane utili da ${weekText(ore.data.settimana_riferimento)}`
          : "Monte ore e andamento"
      }
      actions={
        ore.data ? (
          <>
            {ore.data.n_problemi ? <Badge tone="warn">{ore.data.n_problemi} da controllare</Badge> : null}
            <label className="flex items-center gap-2 text-xs">
              <input
                type="checkbox"
                checked={soloProblemi}
                onChange={(e) => setSoloProblemi(e.target.checked)}
              />
              Solo problemi
            </label>
          </>
        ) : null
      }
    >
      {ore.isLoading ? <LoadingState /> : null}
      {ore.isError ? <ErrorState error={ore.error} onRetry={() => void ore.refetch()} /> : null}
      {ore.data ? (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_24rem]">
          <Panel title="Docenti">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="label-mono text-muted-foreground">
                  <tr>
                    <th className="py-2 pr-3">Docente</th>
                    <th className="pr-3 text-right">Fatte</th>
                    <th className="pr-3 text-right">Residuo</th>
                    <th className="pr-3 text-right">Servono/sett</th>
                    <th className="pr-3 text-right">Disponibili/sett</th>
                    <th className="pr-3">Andamento</th>
                    <th>Stato</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((d) => (
                    <tr
                      key={d.docente_id}
                      className={`cursor-pointer border-t border-border/50 hover:bg-accent/40 ${
                        d.docente_id === selected ? "bg-accent/40" : ""
                      }`}
                      onClick={() => setSelected(d.docente_id)}
                    >
                      <td className="py-2 pr-3 font-medium">{d.nome}</td>
                      <td className="pr-3 text-right tabular-nums">{d.ore_erogate}h</td>
                      <td className="pr-3 text-right tabular-nums">{d.residuo}h</td>
                      <td className="pr-3 text-right tabular-nums">
                        {d.necessarie_settimana == null ? "—" : `${d.necessarie_settimana}h`}
                      </td>
                      <td className="pr-3 text-right tabular-nums">{d.capacita_settimana}h</td>
                      <td className="pr-3">
                        <Spark serie={d.serie} />
                      </td>
                      <td>
                        <Badge tone={STATO[d.stato]?.tone ?? "neutral"}>{STATO[d.stato]?.label ?? d.stato}</Badge>
                      </td>
                    </tr>
                  ))}
                  {rows.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="py-6 text-center text-muted-foreground">
                        {soloProblemi ? "Nessun docente da controllare." : "Nessun docente."}
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </Panel>

          <Detail docente={current} />
        </div>
      ) : null}
    </AppShell>
  );
}

function weekText(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso + "T00:00:00").toLocaleDateString("it-IT", { day: "numeric", month: "long" });
}

function Spark({ serie }: { serie: OreSettimana[] }) {
  const last = serie.slice(-8);
  if (!last.length) return <span className="text-muted-foreground">—</span>;
  const max = Math.max(1, ...last.map((s) => s.ore));
  return (
    <svg width={last.length * 8} height="18" aria-hidden>
      {last.map((s, i) => {
        const h = Math.max(1, (s.ore / max) * 16);
        return (
          <rect
            key={s.settimana}
            x={i * 8}
            y={18 - h}
            width="6"
            height={h}
            className={s.stato === "APPROVATO" ? "fill-primary" : "fill-muted-foreground/40"}
          />
        );
      })}
    </svg>
  );
}

function Detail({ docente }: { docente: OreDocenteRiga | null }) {
  if (!docente) {
    return (
      <Panel title="Dettaglio">
        <p className="text-xs text-muted-foreground">Scegli un docente dalla tabella.</p>
      </Panel>
    );
  }
  const stato = STATO[docente.stato];
  return (
    <Panel title={docente.nome}>
      <div className="space-y-4 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={stato?.tone ?? "neutral"}>{stato?.label ?? docente.stato}</Badge>
          <span className="text-muted-foreground">{docente.tipo === "ASSUNTO" ? "Assunto" : "A contratto"}</span>
        </div>
        {docente.messaggio ? (
          <p
            className={`rounded-xl border-l-2 px-3 py-2 ${
              docente.stato === "NON_RAGGIUNGIBILE"
                ? "border-conflict bg-conflict/10"
                : docente.stato === "IN_LINEA" || docente.stato === "COMPLETATO"
                  ? "border-border bg-accent/30"
                  : "border-warn bg-warn/10"
            }`}
          >
            {docente.messaggio}
            {docente.stato === "NON_RAGGIUNGIBILE" ? (
              <>
                {" "}
                Per rientrare: più disponibilità nella pagina «Disponibilità», meno ore da fare in «Dati
                scuola → Assegnazioni», oppure più settimane utili.
              </>
            ) : null}
          </p>
        ) : null}

        <dl className="grid grid-cols-2 gap-2">
          <Stat label="Ore fatte" value={`${docente.ore_erogate}h`} />
          <Stat label="Residuo" value={`${docente.residuo}h`} />
          <Stat label="Servono a settimana" value={docente.necessarie_settimana == null ? "—" : `${docente.necessarie_settimana}h`} />
          <Stat label="Ritmo recente" value={docente.ritmo_recente == null ? "—" : `${docente.ritmo_recente}h`} />
        </dl>

        <div>
          <div className="label-mono mb-1">Ore per settimana</div>
          <Bars docente={docente} />
          <p className="mt-1 text-[11px] text-muted-foreground">
            Barre piene: settimane approvate. Barre chiare: bozza. Linea: ore necessarie a settimana.
          </p>
        </div>

        <div>
          <div className="label-mono mb-1">Per classe</div>
          <ul className="space-y-1">
            {docente.assegnazioni.map((a, i) => (
              <li key={`${a.classe}-${a.tipo}-${i}`} className="flex items-center gap-2">
                <span className="min-w-0 flex-1">
                  {a.classe} · {a.tipo}
                </span>
                <span className="tabular-nums text-muted-foreground">
                  {a.ore_erogate}/{a.ore_totali}h · residuo {a.residuo}h
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </Panel>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl bg-accent/30 px-3 py-2">
      <dt className="text-[11px] text-muted-foreground">{label}</dt>
      <dd className="font-display text-sm font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

function Bars({ docente }: { docente: OreDocenteRiga }) {
  const serie = docente.serie;
  if (!serie.length) return <p className="text-muted-foreground">Nessuna settimana generata.</p>;
  const necessarie = docente.necessarie_settimana ?? 0;
  const max = Math.max(1, necessarie, ...serie.map((s) => s.ore));
  const W = 320;
  const H = 110;
  const bw = Math.min(18, (W - 8) / serie.length - 3);
  const y = (v: number) => H - 14 - (v / max) * (H - 24);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Ore per settimana">
      {serie.map((s, i) => {
        const x = 4 + i * (bw + 3);
        return (
          <g key={s.settimana}>
            <rect
              x={x}
              y={y(s.ore)}
              width={bw}
              height={H - 14 - y(s.ore)}
              className={s.stato === "APPROVATO" ? "fill-primary" : "fill-muted-foreground/40"}
            >
              <title>{`${weekText(s.settimana)}: ${s.ore}h${s.target != null ? ` (target di allora ${s.target}h)` : ""}`}</title>
            </rect>
            {i % Math.ceil(serie.length / 6) === 0 ? (
              <text x={x} y={H - 2} fontSize="8" className="fill-muted-foreground">
                {weekText(s.settimana).replace(/\s\w+$/, "")}
              </text>
            ) : null}
          </g>
        );
      })}
      {necessarie > 0 ? (
        <line x1="0" x2={W} y1={y(necessarie)} y2={y(necessarie)} strokeDasharray="4 3" className="stroke-warn" strokeWidth="1.5" />
      ) : null}
    </svg>
  );
}
