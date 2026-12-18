import { createFileRoute, Link } from "@tanstack/react-router";
import { AppShell } from "@/components/AppShell";
import { isSegreteria } from "@/lib/api";

export const Route = createFileRoute("/menu")({
  head: () => ({
    meta: [
      { title: "Panoramica · Orario scolastico" },
      {
        name: "description",
        content: "Menu principale: disponibilità docenti, generazione orario e dati scuola.",
      },
      { property: "og:title", content: "Panoramica · Orario scolastico" },
      { property: "og:description", content: "Menu principale della piattaforma orari." },
    ],
  }),
  component: MenuPage,
});

const CARDS = [
  {
    to: "/disponibilita",
    title: "Disponibilità docenti",
    desc: "Griglia settimanale ore × giorni per ogni docente.",
  },
  {
    to: "/orario",
    title: "Genera orario",
    desc: "Solver, deroghe, approvazione ed esportazione PDF.",
  },
  {
    to: "/ore-docenti",
    title: "Ore docenti",
    desc: "Ore fatte, residuo e andamento: chi è in ritardo o fuori portata.",
  },
  {
    to: "/dati",
    title: "Dati scuola",
    desc: "Calendario, docenti, classi, assegnazioni, accoppiamenti.",
  },
] as const;

function MenuPage() {
  const cards = CARDS.filter((c) => !isSegreteria() || c.to === "/disponibilita" || c.to === "/orario" || c.to === "/ore-docenti");
  return (
    <AppShell title="Panoramica" subtitle="Anno formativo in corso">
      <div className="grid max-w-4xl grid-cols-2 gap-4">
        {cards.map((c) => (
          <Link
            key={c.to}
            to={c.to}
            className="glass rounded-2xl p-5 transition-colors hover:bg-accent/40"
          >
            <h2 className="font-display text-sm font-semibold">{c.title}</h2>
            <p className="mt-1 text-xs text-muted-foreground">{c.desc}</p>
          </Link>
        ))}
      </div>
    </AppShell>
  );
}
