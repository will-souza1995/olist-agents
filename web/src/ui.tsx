import { useCallback, useEffect, useRef, useState } from "react";
import {
  Briefcase, Bug, Circle, CircleCheck, CircleX, Clock, GitBranch, HeartHandshake, ListChecks, LoaderCircle, ShieldCheck, Truck,
  UserRound, Workflow,
  type LucideIcon,
} from "lucide-react";

// ---- formatação PT-BR ---------------------------------------------------------------
export const fmtNum = (n: number | null | undefined, d = 1) =>
  n == null ? "—" : Number(n).toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });
export const fmtInt = (n: number | null | undefined) => (n == null ? "—" : Math.round(Number(n)).toLocaleString("pt-BR"));
export const fmtPct = (n: number | null | undefined, d = 1) => (n == null ? "—" : `${fmtNum(n, d)}%`);
export const fmtUsd = (n: number | null | undefined, d = 4) => (n == null ? "—" : `US$ ${Number(n).toFixed(d)}`);
export function fmtData(s: string | null | undefined, hora = false) {
  if (!s) return "—";
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return s;
  return d.toLocaleString("pt-BR", hora ? { dateStyle: "short", timeStyle: "short" } : { dateStyle: "short" });
}
export const semSublinhado = (s: string | null | undefined) => String(s ?? "").replace(/_/g, " ");

export const movimentoReduzido = () =>
  typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

// ---- dados com estado de carregamento ----------------------------------------------
export function useDados<T>(carregar: () => Promise<T>, deps: unknown[] = []) {
  const [dados, setDados] = useState<T | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [carregando, setCarregando] = useState(true);
  const ref = useRef(carregar);
  ref.current = carregar;
  const recarregar = useCallback(() => {
    setCarregando(true);
    ref
      .current()
      .then((d) => {
        setDados(d);
        setErro(null);
      })
      .catch((e: Error) => setErro(e.message))
      .finally(() => setCarregando(false));
  }, []);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(recarregar, deps);
  return { dados, erro, carregando, recarregar };
}

// Conta de 0 até o valor em ~0,9 s (desligado com movimento reduzido).
export function useContagem(alvo: number | null | undefined, ms = 900) {
  const [valor, setValor] = useState(movimentoReduzido() ? alvo ?? 0 : 0);
  useEffect(() => {
    if (alvo == null) return;
    if (movimentoReduzido()) {
      setValor(alvo);
      return;
    }
    let quadro = 0;
    const inicio = performance.now();
    const passo = (agora: number) => {
      const t = Math.min(1, (agora - inicio) / ms);
      setValor(alvo * (1 - Math.pow(1 - t, 3)));
      if (t < 1) quadro = requestAnimationFrame(passo);
    };
    quadro = requestAnimationFrame(passo);
    return () => cancelAnimationFrame(quadro);
  }, [alvo, ms]);
  return valor;
}

// Verdadeiro um quadro depois de montar: serve para animar larguras a partir de zero.
export function useMontado() {
  const [montado, setMontado] = useState(false);
  useEffect(() => {
    const q = requestAnimationFrame(() => setMontado(true));
    return () => cancelAnimationFrame(q);
  }, []);
  return montado;
}

export function Esqueleto({ linhas = 3, altura = 18 }: { linhas?: number; altura?: number }) {
  return (
    <div className="esqueleto" aria-busy="true" aria-label="Carregando">
      {Array.from({ length: linhas }, (_, i) => (
        <span key={i} style={{ height: altura, width: `${92 - ((i * 17) % 35)}%` }} />
      ))}
    </div>
  );
}

export function Estado({ erro, carregando, vazio, children, linhas }: {
  erro?: string | null; carregando?: boolean; vazio?: string | false; children?: React.ReactNode; linhas?: number;
}) {
  if (erro) return <Aviso tom="erro">{erro}</Aviso>;
  if (carregando) return <Esqueleto linhas={linhas ?? 4} />;
  if (vazio) return <div className="vazio"><Workflow size={28} strokeWidth={1.4} /><span>{vazio}</span></div>;
  return <>{children}</>;
}

export function Aviso({ tom = "info", children }: { tom?: "info" | "erro" | "atencao"; children: React.ReactNode }) {
  return <div className={`aviso ${tom}`} role={tom === "erro" ? "alert" : "status"}>{children}</div>;
}

// ---- etiquetas ----------------------------------------------------------------------
type Tom = "ok" | "atencao" | "critico" | "info" | "neutro";
const ICONE_TOM: Record<Tom, LucideIcon> = { ok: CircleCheck, atencao: Clock, critico: CircleX, info: LoaderCircle, neutro: Circle };
const STATUS: Record<string, [string, Tom]> = {
  aberto: ["Aberto", "neutro"],
  recebido: ["Recebido", "info"],
  em_triagem: ["Em triagem", "info"],
  delegado: ["Delegado", "info"],
  em_investigacao: ["Em investigação", "info"],
  em_avaliacao: ["Executivo avaliando", "info"],
  criada: ["Criada", "neutro"],
  recusada: ["Recusada", "critico"],
  em_execucao: ["Em execução", "info"],
  respondida: ["Respondida", "ok"],
  rodando: ["Rodando", "info"],
  pausada: ["Pausada", "atencao"],
  interrompida: ["Interrompida", "critico"],
  em_andamento: ["Em andamento", "info"],
  aguardando_humano: ["Aguardando pessoa", "atencao"],
  concluido: ["Concluído", "ok"],
  falhou: ["Falhou", "critico"],
  bloqueado: ["Bloqueado", "critico"],
  pendente: ["Pendente", "atencao"],
  aprovada: ["Aprovada", "ok"],
  rejeitada: ["Rejeitada", "critico"],
  concluida: ["Concluída", "ok"],
  executando: ["Executando", "info"],
  bloqueada: ["Bloqueada", "critico"],
};
export function Etiqueta({ tom, children }: { tom: Tom; children: React.ReactNode }) {
  const Icone = ICONE_TOM[tom];
  return (
    <span className={`etiqueta ${tom}`}>
      <Icone size={12} strokeWidth={2.4} className={tom === "info" ? "gira" : undefined} aria-hidden />
      {children}
    </span>
  );
}
export function Status({ valor }: { valor: string }) {
  const [rotulo, tom] = STATUS[valor] || [valor, "neutro"];
  return <Etiqueta tom={tom}>{rotulo}</Etiqueta>;
}
export function Risco({ nivel }: { nivel?: string | null }) {
  if (!nivel) return <span className="mudo">a calcular</span>;
  const tom: Tom = nivel === "alto" ? "critico" : nivel === "medio" ? "atencao" : "ok";
  return <Etiqueta tom={tom}>risco {nivel === "medio" ? "médio" : nivel}</Etiqueta>;
}

export const TIPOS: Record<string, string> = {
  avaliacao: "Avaliação",
  pedido: "Pedido",
  pergunta: "E2 · Pergunta",
  resumo: "E1 · Resumo",
  engenharia: "Engenharia · QA",
};

// ---- identidade visual dos atores ---------------------------------------------------
export type Ator = "jornada" | "logistico" | "executivo" | "regra" | "guardrail" | "humano" | "governanca" | "qa" | "sec" | "dev";
export const ATORES: Record<Ator, { nome: string; icone: LucideIcon }> = {
  jornada: { nome: "Jornada do Cliente", icone: HeartHandshake },
  logistico: { nome: "Logístico", icone: Truck },
  executivo: { nome: "Executivo", icone: Briefcase },
  regra: { nome: "Regra", icone: Workflow },
  guardrail: { nome: "Guardrail", icone: ShieldCheck },
  humano: { nome: "Pessoa", icone: UserRound },
  governanca: { nome: "Governança", icone: ShieldCheck },
  qa: { nome: "Agente de QA", icone: ListChecks },
  sec: { nome: "Agente de Sec", icone: Bug },
  dev: { nome: "Agente de Dev", icone: GitBranch },
};
export const STATUS_ATIVOS = ["aberto", "em_andamento", "recebido", "em_triagem", "delegado", "em_investigacao", "em_avaliacao"];
export const ATOR_DO_TIPO: Record<string, Ator> = { avaliacao: "jornada", pedido: "logistico", pergunta: "executivo", resumo: "executivo", engenharia: "governanca" };

export function faixa(ator: string): Ator {
  const a = ator.toLowerCase();
  if (a.startsWith("humano")) return "humano";
  if (a.includes("regra")) return "regra";
  if (a.includes("guardrail")) return "guardrail";
  if (a.includes("governanca")) return "governanca";
  if (a.includes("jornada")) return "jornada";
  if (a.includes("log")) return "logistico";
  if (a.includes("executivo")) return "executivo";
  return "regra";
}

export function Avatar({ ator, tamanho = 36, vivo = false }: { ator: Ator; tamanho?: number; vivo?: boolean }) {
  const Icone = ATORES[ator].icone;
  return (
    <span className={`avatar c-${ator}${vivo ? " vivo" : ""}`} style={{ width: tamanho, height: tamanho }} aria-hidden>
      <Icone size={Math.round(tamanho * 0.5)} strokeWidth={1.8} />
    </span>
  );
}

// ---- blocos de página ---------------------------------------------------------------
export function Secao({ titulo, acao, children, sub, icone: Icone }: {
  titulo: string; sub?: React.ReactNode; acao?: React.ReactNode; children: React.ReactNode; icone?: LucideIcon;
}) {
  return (
    <section className="secao">
      <header>
        <div className="secao-titulo">
          {Icone && <span className="secao-icone"><Icone size={18} strokeWidth={1.9} /></span>}
          <div>
            <h2>{titulo}</h2>
            {sub && <p className="sub">{sub}</p>}
          </div>
        </div>
        {acao}
      </header>
      {children}
    </section>
  );
}

export function Kpi({ rotulo, numero, formato, nota, icone: Icone, destaque }: {
  rotulo: string; numero: number | null | undefined; formato: (v: number) => string; nota?: string; icone?: LucideIcon;
  destaque?: boolean;
}) {
  const v = useContagem(numero ?? null);
  return (
    <div className={`kpi${destaque ? " destaque" : ""}`}>
      <div className="kpi-topo">
        <span>{rotulo}</span>
        {Icone && <Icone size={16} strokeWidth={1.8} aria-hidden />}
      </div>
      <strong>{numero == null ? "—" : formato(v)}</strong>
      {nota && <small>{nota}</small>}
    </div>
  );
}

// Barras horizontais: uma série, um tom, rótulo de valor no fim de cada barra.
export function Barras({ linhas, formato = (v: number) => fmtNum(v, 2), max }: {
  linhas: { rotulo: string; valor: number; detalhe?: string }[]; formato?: (v: number) => string; max?: number;
}) {
  const montado = useMontado();
  const topo = max ?? Math.max(...linhas.map((l) => l.valor), 0.0001);
  return (
    <div className="barras" role="table">
      {linhas.map((l, i) => (
        <div className="barra" role="row" key={l.rotulo} title={l.detalhe}>
          <span role="cell">{l.rotulo}</span>
          <div className="trilho" role="cell">
            <div
              className="preenchido"
              style={{ width: montado ? `${(l.valor / topo) * 100}%` : 0, transitionDelay: `${i * 60}ms` }}
            />
          </div>
          <b role="cell">{formato(l.valor)}</b>
          {l.detalhe && <small role="cell">{l.detalhe}</small>}
        </div>
      ))}
    </div>
  );
}

// Medidor circular (orçamento).
export function Anel({ fracao, rotulo, centro }: { fracao: number; rotulo: string; centro: React.ReactNode }) {
  const montado = useMontado();
  const r = 52;
  const c = 2 * Math.PI * r;
  const f = Math.max(0, Math.min(1, fracao));
  return (
    <figure className="anel" aria-label={rotulo}>
      <svg viewBox="0 0 120 120" width="140" height="140">
        <circle cx="60" cy="60" r={r} className="anel-trilho" />
        <circle
          cx="60" cy="60" r={r} className="anel-valor"
          strokeDasharray={c} strokeDashoffset={montado ? c * (1 - f) : c}
          transform="rotate(-90 60 60)"
        />
      </svg>
      <figcaption>{centro}</figcaption>
    </figure>
  );
}

export function Json({ valor }: { valor: unknown }) {
  return <pre className="json">{JSON.stringify(valor, null, 2)}</pre>;
}

// Objeto simples como lista de pares; valores aninhados caem para JSON.
export function Pares({ valor }: { valor: Record<string, unknown> }) {
  return (
    <dl className="pares">
      {Object.entries(valor).map(([k, v]) => (
        <div key={k} className="par">
          <dt>{semSublinhado(k)}</dt>
          <dd>{v !== null && typeof v === "object" ? <Json valor={v} /> : typeof v === "boolean" ? (v ? "sim" : "não") : String(v ?? "—")}</dd>
        </div>
      ))}
    </dl>
  );
}
