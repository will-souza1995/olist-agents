// Peças da tela Operação: replay da execução real de uma rodada, mapa por estado e a confiança nas decisões.
import { useEffect, useMemo, useRef, useState } from "react";
import { Handshake, PencilLine, ThumbsDown } from "lucide-react";
import type { Caso } from "./api";
import { assunto } from "./negocio";
import { movimentoReduzido } from "./ui";

export const NAT_COR: Record<string, string> = {
  risco_de_postagem: "#0a4ee4", produto_errado_ou_diferente: "#e64e36", pedido_incompleto: "#f59e0b",
  defeito_ou_qualidade: "#7c3aed", atraso_na_entrega: "#0e7490", nao_recebimento: "#db2777", transporte: "#0891b2", outro: "#94a3b8",
};
export const corDe = (natureza?: string | null) => NAT_COR[natureza || ""] || "#94a3b8";

// Estado do cliente afetado: avaliação "· RJ"; pedido "· SP→RJ" (destino).
export const ufDe = (titulo: string) => titulo.match(/([A-Z]{2})\s*$/)?.[1] ?? null;

// ---- replay ------------------------------------------------------------------------------
export type CasoNoTempo = { id: string; chega: number; sai: number; pessoa: boolean; cor: string; titulo: string; natureza: string | null };
export type Voo = { id: string; p: number; pessoa: boolean; cor: string; titulo: string };
export type Quadro = { chegaram: number; resolvidos: number; pessoas: number; voos: Voo[]; t: number };

const MAX_CASO_MS = 15 * 60_000; // decisões humanas dias depois não esticam a linha do tempo dos agentes

export function linhaDoTempo(casos: Caso[], comPessoa: Set<string>) {
  const ops = casos.filter((c) => c.tipo === "avaliacao" || c.tipo === "pedido");
  if (!ops.length) return null;
  const ini = Math.min(...ops.map((c) => +new Date(c.criado_em)));
  const fimDe = (c: Caso) => Math.min(+new Date(c.atualizado_em), +new Date(c.criado_em) + MAX_CASO_MS);
  const fim = Math.max(...ops.map(fimDe));
  const span = Math.max(1, fim - ini);
  const itens: CasoNoTempo[] = ops.map((c) => {
    const chega = (+new Date(c.criado_em) - ini) / span;
    return {
      id: c.id, chega, sai: Math.max(chega + 0.02, (fimDe(c) - ini) / span),
      pessoa: comPessoa.has(c.id) || c.status === "aguardando_humano" || c.status === "falhou",
      cor: corDe((c as any).natureza), titulo: c.titulo, natureza: (c as any).natureza ?? null,
    };
  });
  return { itens, realMs: span, data: (ops[0] as any).data_historica as string | undefined };
}

export function quadroEm(itens: CasoNoTempo[], t: number): Quadro {
  const q: Quadro = { chegaram: 0, resolvidos: 0, pessoas: 0, voos: [], t };
  for (const c of itens) {
    if (c.chega > t) continue;
    q.chegaram++;
    if (c.sai <= t) { if (c.pessoa) q.pessoas++; else q.resolvidos++; continue; }
    q.voos.push({ id: c.id, p: (t - c.chega) / (c.sai - c.chega), pessoa: c.pessoa, cor: c.cor, titulo: c.titulo });
  }
  return q;
}

// Toca t de 0 a 1 em `duracao` ms; pausa e retoma sem perder o ponto.
export function useReplay(duracao = 20_000) {
  const [t, setT] = useState<number | null>(null);
  const [tocando, setTocando] = useState(false);
  const base = useRef({ inicio: 0, de: 0 });
  useEffect(() => {
    if (!tocando) return;
    let quadro = 0;
    base.current.inicio = performance.now();
    const passo = (agora: number) => {
      const v = Math.min(1, base.current.de + (agora - base.current.inicio) / duracao);
      setT(v);
      if (v < 1) quadro = requestAnimationFrame(passo);
      else setTocando(false);
    };
    quadro = requestAnimationFrame(passo);
    return () => cancelAnimationFrame(quadro);
  }, [tocando, duracao]);
  return {
    t, tocando,
    tocar: () => {
      if (movimentoReduzido()) { setT(1); return; }
      base.current.de = t == null || t >= 1 ? 0 : t;
      setT(base.current.de);
      setTocando(true);
    },
    pausar: () => { base.current.de = t ?? 0; setTocando(false); },
    sair: () => { setTocando(false); setT(null); },
  };
}

export function duracaoReal(ms: number) {
  const s = Math.round(ms / 1000);
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}min ${String(s % 60).padStart(2, "0")}s`;
}

// ---- mapa por estado (tile map: cada UF um quadrado na posição aproximada) ---------------------
const GRADE: [string, number, number][] = [
  ["RR", 2, 0], ["AP", 4, 0],
  ["AM", 1, 1], ["PA", 3, 1], ["MA", 4, 1], ["CE", 5, 1], ["RN", 6, 1],
  ["AC", 0, 2], ["RO", 1, 2], ["MT", 2, 2], ["TO", 3, 2], ["PI", 4, 2], ["PE", 5, 2], ["PB", 6, 2],
  ["GO", 3, 3], ["DF", 4, 3], ["BA", 5, 3], ["SE", 6, 3], ["AL", 7, 3],
  ["MS", 2, 4], ["SP", 3, 4], ["MG", 4, 4], ["ES", 5, 4],
  ["PR", 3, 5], ["RJ", 4, 5],
  ["SC", 3, 6],
  ["RS", 3, 7],
];

export function MapaUF({ casos, destaque }: { casos: Caso[]; destaque?: Set<string> }) {
  const [foco, setFoco] = useState<string | null>(null);
  const porUF = useMemo(() => {
    const m: Record<string, { n: number; nat: Record<string, number> }> = {};
    for (const c of casos) {
      if (c.tipo !== "avaliacao" && c.tipo !== "pedido") continue;
      const uf = ufDe(c.titulo);
      if (!uf) continue;
      const item = (m[uf] ||= { n: 0, nat: {} });
      item.n++;
      const k = (c as any).natureza || "outro";
      item.nat[k] = (item.nat[k] || 0) + 1;
    }
    return m;
  }, [casos]);
  const max = Math.max(1, ...Object.values(porUF).map((v) => v.n));
  const lider = Object.entries(porUF).sort((a, b) => b[1].n - a[1].n)[0];
  const info = foco ? porUF[foco] : null;
  const L = 34, G = 4;
  return (
    <div className="mapa">
      <svg viewBox={`0 0 ${8 * (L + G)} ${8 * (L + G)}`} role="img" aria-label="Casos por estado do cliente">
        {GRADE.map(([uf, x, y], i) => {
          const n = porUF[uf]?.n ?? 0;
          const intensidade = n ? 0.18 + 0.82 * (n / max) : 0;
          return (
            <g key={uf} transform={`translate(${x * (L + G)} ${y * (L + G)})`} className={`uf${n ? " tem" : ""}${foco === uf ? " foco" : ""}${destaque?.has(uf) ? " pulso" : ""}`}
              style={{ ["--i" as any]: i }} onMouseEnter={() => setFoco(uf)} onMouseLeave={() => setFoco(null)}>
              <rect width={L} height={L} rx="8" style={{ fill: n ? `rgba(10, 78, 228, ${intensidade})` : undefined }} />
              <text x={L / 2} y={L / 2 + 1} className={intensidade > 0.55 ? "claro" : ""}>{uf}</text>
              {n > 0 && <text x={L - 5} y={10} className={`uf-n${intensidade > 0.55 ? " claro" : ""}`}>{n}</text>}
            </g>
          );
        })}
      </svg>
      <div className="mapa-legenda" aria-live="polite">
        {info && foco ? (
          <>
            <strong>{foco}</strong>
            <span>{info.n} {info.n === 1 ? "caso" : "casos"}</span>
            <ul>{Object.entries(info.nat).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([k, n]) => (
              <li key={k}><i style={{ background: corDe(k) }} />{assunto(k)} <b>{n}</b></li>
            ))}</ul>
          </>
        ) : lider ? (
          <>
            <strong>{lider[0]}</strong>
            <span>lidera com {lider[1].n} {lider[1].n === 1 ? "caso" : "casos"}</span>
            <small>{Object.keys(porUF).length} estados · passe o mouse</small>
          </>
        ) : <small>Sem casos.</small>}
      </div>
    </div>
  );
}

// ---- confiança: a pessoa concordou com o agente? ---------------------------------------------
export type Concordancia = { decididas: number; como_o_agente: number; com_ajuste: number; discordou: number; taxa: number | null };

export function Confianca({ c }: { c: Concordancia | undefined }) {
  if (!c) return null;
  const total = Math.max(1, c.decididas);
  const partes = [
    { k: "igual", n: c.como_o_agente, rotulo: "como o agente propôs", icone: Handshake },
    { k: "ajuste", n: c.com_ajuste, rotulo: "com ajuste", icone: PencilLine },
    { k: "contra", n: c.discordou, rotulo: "discordou", icone: ThumbsDown },
  ];
  return (
    <section className="confianca-op" aria-label="Concordância das pessoas com os agentes">
      <h2>Confiança nos agentes</h2>
      {c.decididas === 0 ? <p className="mudo">Nenhuma decisão tomada ainda.</p> : (
        <>
          <div className="confianca-topo">
            <strong>{Math.round((c.taxa ?? 0) * 100)}%</strong>
            <span>das decisões seguiram o agente<small>{c.decididas} {c.decididas === 1 ? "decisão" : "decisões"}{c.decididas < 20 ? " · amostra pequena" : ""}</small></span>
          </div>
          <div className="confianca-barra">
            {partes.map((p) => p.n > 0 && <span key={p.k} className={p.k} style={{ flexGrow: p.n / total }} />)}
          </div>
          <ul className="confianca-lista">
            {partes.map((p) => <li key={p.k} className={p.k}><p.icone size={14} />{p.rotulo}<b>{p.n}</b></li>)}
          </ul>
        </>
      )}
    </section>
  );
}
