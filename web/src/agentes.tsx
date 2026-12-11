// Agentes: a equipe como um organograma vivo (Executivo orquestra, especialistas investigam, guardrails em volta,
// pessoa por exceção). Clicar num agente abre a ficha dele: o que sabe fazer, com quais ferramentas, o que entrega,
// as regras que não quebra e o prompt versionado. Números de uso vêm do registro de execuções (/custos).
import { Fragment, useMemo, useState } from "react";
import { ArrowRight, BookOpenText, FileText, Hand, ShieldCheck, Sparkles, UserRound, Wrench, X } from "lucide-react";
import { get, type FichaAgente } from "./api";
import { FERRAMENTAS } from "./Fluxo";
import { Avatar, Estado, fmtInt, fmtUsd, useDados, type Ator } from "./ui";

type Uso = { execucoes: number; custo_usd: number; tokens: number };
type Custos = { por_agente: Record<string, Uso> };
type Modo = FichaAgente["modos"][number];

// nomes curtos para a ficha (o mapa do Fluxo usa gerúndio, pensado para a linha do tempo ao vivo)
const NOME_FERRAMENTA: Record<string, string> = {
  ler_avaliacao: "avaliação", consultar_pedido: "pedido", ler_caso_recebido: "caso recebido",
  ler_respostas_dos_especialistas: "retorno do especialista", competencias_dos_especialistas: "matriz de competências",
};
const DELEGA: Record<string, Ator> = { consultar_agente_logistico: "logistico", consultar_agente_jornada: "jornada" };
const NOME_CURTO: Record<string, string> = { executivo: "Executivo", jornada: "Jornada do Cliente", logistico: "Logístico" };
const PAPEL: Record<string, string> = { executivo: "orquestra", jornada: "cuida do cliente", logistico: "cuida da entrega" };

function usoDe(custos: Custos | null, chave: (k: string) => boolean): Uso {
  return Object.entries(custos?.por_agente || {}).filter(([k]) => chave(k)).reduce(
    (t, [, v]) => ({ execucoes: t.execucoes + v.execucoes, custo_usd: t.custo_usd + Number(v.custo_usd), tokens: t.tokens + v.tokens }),
    { execucoes: 0, custo_usd: 0, tokens: 0 });
}

export function Agentes() {
  const fichas = useDados(() => get<FichaAgente[]>("/agentes"));
  const custos = useDados(() => get<Custos>("/custos"));
  const [sel, setSel] = useState("executivo");
  const [doc, setDoc] = useState<{ titulo: string; arquivo?: string; texto: string; ator: string } | null>(null);
  const lista = fichas.dados || [];
  const porId = Object.fromEntries(lista.map((f) => [f.id, f]));
  const atual = porId[sel] || lista[0];

  const totais = useMemo(() => ({
    modos: lista.reduce((n, f) => n + f.modos.length, 0),
    ferramentas: new Set(lista.flatMap((f) => f.modos.flatMap((m) => m.ferramentas.filter((t) => !DELEGA[t])))).size,
    regras: lista.reduce((n, f) => n + f.modos.reduce((k, m) => k + m.guardrails.length, 0), 0),
    execucoes: usoDe(custos.dados, () => true).execucoes,
  }), [lista, custos.dados]);

  return (
    <div className="equipe">
      <Estado erro={fichas.erro} carregando={fichas.carregando}>
        <section className="equipe-palco">
          <div className="equipe-titulo">
            <h1>A equipe</h1>
            <p>3 agentes, um orquestra e dois investigam. Guardrails em toda entrada e saída; pessoa só por exceção.</p>
            <div className="equipe-numeros">
              <div><strong>{totais.modos}</strong><span>modos de trabalho</span></div>
              <div><strong>{totais.ferramentas}</strong><span>ferramentas</span></div>
              <div><strong>{totais.regras}</strong><span>regras (guardrails)</span></div>
              <div><strong>{fmtInt(totais.execucoes)}</strong><span>execuções reais</span></div>
            </div>
          </div>
          <Organograma fichas={porId} custos={custos.dados} sel={sel} escolher={setSel} />
        </section>

        {atual && (
          <Ficha key={atual.id} ficha={atual} custos={custos.dados}
            abrir={(titulo, texto, arquivo) => setDoc({ titulo, texto, arquivo, ator: atual.id })} />
        )}
      </Estado>
      {doc && <GavetaPrompt doc={doc} fechar={() => setDoc(null)} />}
    </div>
  );
}

// ---- organograma: posições em % sobre um SVG com as conexões animadas -------------------------
const POS: Record<string, { x: number; y: number }> = { executivo: { x: 50, y: 21 }, jornada: { x: 20, y: 73 }, logistico: { x: 80, y: 73 } };
const BASE_EXEC = 39;   // borda de baixo do cartão do Executivo (em % da altura)
const TOPO_ESPEC = 55;  // borda de cima dos cartões dos especialistas

function Organograma({ fichas, custos, sel, escolher }: {
  fichas: Record<string, FichaAgente>; custos: Custos | null; sel: string; escolher: (id: string) => void;
}) {
  const conexoes: [string, string][] = [["executivo", "jornada"], ["executivo", "logistico"]];
  return (
    <div className="organo" role="group" aria-label="Organograma dos agentes">
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="organo-linhas" aria-hidden>
        <rect x="2" y="3" width="96" height="94" rx="6" className="organo-escudo" />
        {conexoes.map(([a, b]) => {
          const d = `M ${POS[a].x} ${BASE_EXEC} C ${POS[a].x} ${BASE_EXEC + 10}, ${POS[b].x} ${TOPO_ESPEC - 12}, ${POS[b].x} ${TOPO_ESPEC}`;
          return (
            <g key={b}>
              <path d={d} className="organo-trilha" vectorEffect="non-scaling-stroke" />
              <circle r="1.1" className={`organo-pulso c-${b}`}><animateMotion dur="2.6s" repeatCount="indefinite" path={d} /></circle>
              <circle r="1.1" className="organo-pulso volta"><animateMotion dur="2.6s" begin="1.3s" repeatCount="indefinite" path={d} keyPoints="1;0" keyTimes="0;1" calcMode="linear" /></circle>
            </g>
          );
        })}
        <path d={`M 50 ${BASE_EXEC} L 50 70`} className="organo-trilha excecao" vectorEffect="non-scaling-stroke" />
      </svg>
      <span className="organo-escudo-rotulo"><ShieldCheck size={13} /> guardrails</span>

      {Object.entries(POS).map(([id, p]) => {
        const f = fichas[id];
        if (!f) return null;
        const uso = usoDe(custos, (k) => k.startsWith(`${f.nome} · `));
        return (
          <button key={id} className={`organo-no c-${id}${sel === id ? " ativo" : ""}`} style={{ left: `${p.x}%`, top: `${p.y}%` }}
            onClick={() => escolher(id)} aria-pressed={sel === id}>
            <Avatar ator={id as Ator} tamanho={id === "executivo" ? 58 : 50} vivo={sel === id} />
            <b>{NOME_CURTO[id]}</b>
            <small>{PAPEL[id]} · {f.modos.map((m) => m.codigo === "analista" ? "A" : m.codigo).join(" ")}</small>
            <em>{fmtInt(uso.execucoes)} {uso.execucoes === 1 ? "execução" : "execuções"}</em>
          </button>
        );
      })}
      <div className="organo-pessoa" style={{ left: "50%", top: "74%" }}>
        <Hand size={14} /> pessoa por exceção
      </div>
    </div>
  );
}

// ---- ficha do agente selecionado --------------------------------------------------------------
function Ficha({ ficha, custos, abrir }: { ficha: FichaAgente; custos: Custos | null; abrir: (t: string, texto: string, arq?: string) => void }) {
  const uso = usoDe(custos, (k) => k.startsWith(`${ficha.nome} · `));
  return (
    <section className={`ficha-v2 c-${ficha.id}`}>
      <header className="ficha-topo">
        <Avatar ator={ficha.id as Ator} tamanho={64} />
        <div className="ficha-id">
          <small>{ficha.nome}</small>
          <h2>{ficha.objetivo}</h2>
          <button className="link" onClick={() => abrir(`Persona · ${NOME_CURTO[ficha.id]}`, ficha.persona)}>
            <UserRound size={13} /> ler a persona
          </button>
        </div>
        <div className="ficha-uso">
          <div><strong>{fmtInt(uso.execucoes)}</strong><span>execuções</span></div>
          <div><strong>{fmtUsd(uso.custo_usd, 2)}</strong><span>custo total</span></div>
          <div><strong>{uso.execucoes ? fmtUsd(uso.custo_usd / uso.execucoes, 4) : "—"}</strong><span>por execução</span></div>
        </div>
      </header>

      <h3 className="ficha-secao"><Sparkles size={15} /> O que sabe fazer</h3>
      <div className="modos-v2">
        {ficha.modos.map((m, i) => (
          <CartaoModo key={m.codigo + m.titulo} modo={m} i={i} uso={usoDe(custos, (k) => k === `${ficha.nome} · ${m.codigo}`)}
            abrir={() => abrir(`${m.codigo === "analista" ? "Analista" : m.codigo} · ${m.titulo}`, m.prompt, m.arquivo_prompt)} />
        ))}
      </div>
    </section>
  );
}

function CartaoModo({ modo, i, uso, abrir }: { modo: Modo; i: number; uso: Uso; abrir: () => void }) {
  const saidas = modo.formato_saida.map((s) => s.replace(/_/g, " "));
  return (
    <article className="modo-v2" style={{ ["--i" as any]: i }}>
      <header>
        <span className="modo-codigo">{modo.codigo === "analista" ? "A" : modo.codigo}</span>
        <h4>{modo.titulo}</h4>
      </header>

      <div className="modo-fluxo">
        <div className="modo-col">
          <span className="modo-rotulo"><Wrench size={12} /> consulta</span>
          <div className="modo-ferr">
            {modo.ferramentas.map((t) => {
              if (DELEGA[t]) return <span key={t} className="ferr-v2 delega"><Avatar ator={DELEGA[t]} tamanho={16} /> pede ao {NOME_CURTO[DELEGA[t]]}</span>;
              const F = FERRAMENTAS[t];
              const Icone = F?.icone || Wrench;
              return <span key={t} className={`ferr-v2${F?.rag ? " rag" : ""}`} title={t}><Icone size={12} /> {NOME_FERRAMENTA[t] || F?.rotulo || t.replace(/_/g, " ")}</span>;
            })}
          </div>
        </div>
        <ArrowRight size={16} className="modo-seta" />
        <div className="modo-col">
          <span className="modo-rotulo"><FileText size={12} /> entrega</span>
          <div className="modo-saida">
            {saidas.slice(0, 6).map((s) => <span key={s}>{s}</span>)}
            {saidas.length > 6 && <span className="mais">+{saidas.length - 6}</span>}
          </div>
        </div>
      </div>

      <ul className="modo-regras" aria-label="Guardrails">
        {modo.guardrails.map((g) => <li key={g}><ShieldCheck size={13} /> {g}</li>)}
      </ul>

      <footer>
        <span>{uso.execucoes ? `${fmtInt(uso.execucoes)} ${uso.execucoes === 1 ? "execução" : "execuções"} · ${fmtUsd(uso.custo_usd / uso.execucoes, 4)} cada` : modo.codigo === "analista" ? "roda dentro do E1/E2" : "ainda sem execuções"}</span>
        <button className="link" onClick={abrir}><BookOpenText size={13} /> prompt</button>
      </footer>
    </article>
  );
}

// ---- gaveta com o prompt formatado ------------------------------------------------------------
function GavetaPrompt({ doc, fechar }: { doc: { titulo: string; arquivo?: string; texto: string; ator: string }; fechar: () => void }) {
  return (
    <div className="gaveta-fundo" onClick={fechar}>
      <aside className={`gaveta gaveta-prompt c-${doc.ator}`} onClick={(e) => e.stopPropagation()} role="dialog" aria-label={doc.titulo}>
        <div className="gaveta-topo">
          <Avatar ator={doc.ator as Ator} tamanho={30} />
          <div className="gp-titulo"><b>{doc.titulo}</b>{doc.arquivo && <code>{doc.arquivo}</code>}</div>
          <button className="botao icone-so" onClick={fechar} aria-label="Fechar"><X size={16} /></button>
        </div>
        <div className="gaveta-corpo md">{markdown(doc.texto)}</div>
      </aside>
    </div>
  );
}

// markdown mínimo dos prompts do repositório: títulos, listas, tabelas, **negrito** e `código`
function inline(texto: string) {
  return texto.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((p, i) =>
    p.startsWith("**") ? <b key={i}>{p.slice(2, -2)}</b> : p.startsWith("`") ? <code key={i}>{p.slice(1, -1)}</code> : <Fragment key={i}>{p}</Fragment>);
}

function markdown(texto: string) {
  const linhas = texto.replace(/\r/g, "").split("\n");
  const blocos: React.ReactNode[] = [];
  let i = 0;
  while (i < linhas.length) {
    const l = linhas[i];
    if (!l.trim()) { i++; continue; }
    if (/^#{1,3} /.test(l)) {
      const n = l.match(/^#+/)![0].length;
      const T = (n === 1 ? "h2" : n === 2 ? "h3" : "h4") as "h2";
      blocos.push(<T key={i}>{inline(l.replace(/^#+ /, ""))}</T>);
      i++;
    } else if (l.trim().startsWith("|")) {
      const linhasTab: string[][] = [];
      while (i < linhas.length && linhas[i].trim().startsWith("|")) {
        if (!/^\|[\s:|-]+\|$/.test(linhas[i].trim())) linhasTab.push(linhas[i].trim().slice(1, -1).split("|").map((c) => c.trim()));
        i++;
      }
      const [cab, ...corpo] = linhasTab;
      blocos.push(
        <table key={i}><thead><tr>{cab.map((c, k) => <th key={k}>{inline(c)}</th>)}</tr></thead>
          <tbody>{corpo.map((r, k) => <tr key={k}>{r.map((c, j) => <td key={j}>{inline(c)}</td>)}</tr>)}</tbody></table>);
    } else if (/^\s*([-*]|\d+\.) /.test(l)) {
      const ordenada = /^\s*\d+\./.test(l);
      const itens: { txt: string; sub: boolean }[] = [];
      while (i < linhas.length && /^\s*([-*]|\d+\.) /.test(linhas[i])) {
        itens.push({ txt: linhas[i].replace(/^\s*([-*]|\d+\.) /, ""), sub: /^\s{2,}/.test(linhas[i]) });
        i++;
      }
      const L = ordenada ? "ol" : "ul";
      blocos.push(<L key={i}>{itens.map((it, k) => <li key={k} className={it.sub ? "sub" : ""}>{inline(it.txt)}</li>)}</L>);
    } else {
      blocos.push(<p key={i}>{inline(l)}</p>);
      i++;
    }
  }
  return blocos;
}
