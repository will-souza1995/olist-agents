// Agentes: a equipe como um organograma vivo (Executivo orquestra, especialistas investigam, guardrails em volta,
// pessoa por exceção). Clicar num agente abre a ficha dele: o que sabe fazer, com quais ferramentas, o que entrega,
// as regras que não quebra e o prompt versionado. Números de uso vêm do registro de execuções (/custos).
import { Fragment, useMemo, useState } from "react";
import {
  ArrowRight, BookOpenText, Bug, FileCode2, FileText, FlaskConical, GitBranch, GitPullRequest, Hand, ListChecks, ScrollText,
  ShieldCheck, Sparkles, UserCheck, UserRound, Wrench, X, type LucideIcon,
} from "lucide-react";
import { get, type FichaAgente } from "./api";
import { FERRAMENTAS } from "./Fluxo";
import { Avatar, Estado, Etiqueta, fmtData, fmtInt, fmtUsd, useDados, type Ator } from "./ui";
import { STATUS_RODADA, type Painel } from "./engenharia";

type Uso = { execucoes: number; custo_usd: number; tokens: number };
type Custos = { por_agente: Record<string, Uso> };
type Modo = FichaAgente["modos"][number];

// nomes curtos para a ficha (o mapa do Fluxo usa gerúndio, pensado para a linha do tempo ao vivo)
const NOME_FERRAMENTA: Record<string, string> = {
  ler_avaliacao: "avaliação", consultar_pedido: "pedido", ler_caso_recebido: "caso recebido",
  ler_respostas_dos_especialistas: "retorno do especialista", competencias_dos_especialistas: "matriz de competências",
  panorama_das_notas: "notas do Langfuse", execucoes_com_problema: "execuções com problema", ler_trace: "trace",
  casos_de_teste_existentes: "testes existentes", casos_do_red_team: "red team", testar_ataque: "testar no guardrail",
  testes_que_falham: "testes que falham", ler_regras_atuais: "regras atuais", testar_padrao: "testar regra",
  recusas_do_j1: "recusas do J1", ler_prompt_j1: "prompt do J1", simular_edicao: "simular edição",
};
const ICONE_ENG: Record<string, LucideIcon> = {
  panorama_das_notas: ListChecks, execucoes_com_problema: Bug, ler_trace: ScrollText, casos_de_teste_existentes: FlaskConical,
  casos_do_red_team: Bug, testar_ataque: ShieldCheck, testes_que_falham: FlaskConical, ler_regras_atuais: FileCode2,
  testar_padrao: ShieldCheck, recusas_do_j1: Bug, ler_prompt_j1: FileText, simular_edicao: GitBranch,
};
const DELEGA: Record<string, Ator> = { consultar_agente_logistico: "logistico", consultar_agente_jornada: "jornada" };
const NOME_CURTO: Record<string, string> = {
  executivo: "Executivo", jornada: "Jornada do Cliente", logistico: "Logístico", qa: "QA", sec: "Sec", dev: "Dev",
};
const PAPEL: Record<string, string> = {
  executivo: "orquestra", jornada: "cuida do cliente", logistico: "cuida da entrega",
  qa: "lê os traces e propõe testes", sec: "ataca o guardrail", dev: "corrige e entrega PR",
};
const AREA = { operacao: "operação", engenharia: "engenharia" } as const;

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
    agentes: lista.length,
    modos: lista.reduce((n, f) => n + f.modos.length, 0),
    regras: lista.reduce((n, f) => n + f.modos.reduce((k, m) => k + m.guardrails.length, 0), 0),
    execucoes: usoDe(custos.dados, () => true).execucoes,
  }), [lista, custos.dados]);

  return (
    <div className="equipe">
      <Estado erro={fichas.erro} carregando={fichas.carregando}>
        <section className="equipe-palco">
          <div className="equipe-titulo">
            <div>
              <h1>A equipe</h1>
              <p>Dois times. A <b>operação</b> atende os casos; a <b>engenharia</b> testa a operação e propõe correções.
                Uma pessoa decide as exceções e aprova toda mudança.</p>
            </div>
            <div className="equipe-numeros">
              <div><strong>{totais.agentes}</strong><span>agentes</span></div>
              <div><strong>{totais.modos}</strong><span>modos de trabalho</span></div>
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

// ---- organograma: dois times em % sobre um SVG com as conexões animadas ------------------------
// operação à esquerda (Executivo orquestra, especialistas abaixo, tudo dentro dos guardrails);
// engenharia à direita (QA → Sec → Dev), ligada à operação: lê os traces e devolve PRs.
const POS: Record<string, { x: number; y: number }> = {
  executivo: { x: 27, y: 24 }, jornada: { x: 12, y: 74 }, logistico: { x: 42, y: 74 },
  qa: { x: 86.5, y: 22 }, sec: { x: 86.5, y: 50 }, dev: { x: 86.5, y: 78 },
};
const BASE_EXEC = 42;   // borda de baixo do cartão do Executivo (em % da altura)
const TOPO_ESPEC = 57;  // borda de cima dos cartões dos especialistas
const OP = { x: 0.5, w: 53 };      // zona da operação (em % da largura)
const OBS = { x: 56, w: 15, h: 50 }; // observabilidade (Langfuse), entre os dois times
const ENG = { x: 73.5, w: 26 }; // zona da engenharia

function Organograma({ fichas, custos, sel, escolher }: {
  fichas: Record<string, FichaAgente>; custos: Custos | null; sel: string; escolher: (id: string) => void;
}) {
  const conexoes: [string, string][] = [["executivo", "jornada"], ["executivo", "logistico"]];
  const ciclo = ["M 86.5 31 L 86.5 41", "M 86.5 59 L 86.5 69"];
  // ponte entre os times: a operação grava traces no Langfuse, o QA lê de lá; o PR do Dev volta para a operação
  const traces = `M ${OP.x + OP.w} 22 L ${OBS.x} 22`;
  const leitura = `M ${OBS.x + OBS.w} 22 L ${ENG.x} 22`;
  const pr = `M ${ENG.x} 78 L ${OP.x + OP.w} 78`;
  return (
    <div className="organo" role="group" aria-label="Os dois times de agentes">
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="organo-linhas" aria-hidden>
        <rect x={OP.x} y="4" width={OP.w} height="93" rx="5" className="organo-escudo" />
        <rect x={OBS.x} y="4" width={OBS.w} height={OBS.h} rx="5" className="organo-escudo obs" />
        <rect x={ENG.x} y="4" width={ENG.w} height="93" rx="5" className="organo-escudo lab" />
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
        <path d={`M ${POS.executivo.x} ${BASE_EXEC} L ${POS.executivo.x} 70`} className="organo-trilha excecao" vectorEffect="non-scaling-stroke" />
        {ciclo.map((d) => (
          <g key={d}>
            <path d={d} className="organo-trilha" vectorEffect="non-scaling-stroke" />
            <circle r="0.9" className="organo-pulso c-qa"><animateMotion dur="1.6s" repeatCount="indefinite" path={d} /></circle>
          </g>
        ))}
        {[traces, leitura, pr].map((d, i) => (
          <g key={d}>
            <path d={d} className="organo-trilha ponte" vectorEffect="non-scaling-stroke" />
            <circle r="1" className={`organo-pulso ${i === 2 ? "c-dev" : i ? "c-qa" : "volta"}`}>
              <animateMotion dur="1.6s" begin={i === 1 ? "0.8s" : "0s"} repeatCount="indefinite" path={d} /></circle>
          </g>
        ))}
      </svg>

      <span className="organo-zona op" style={{ left: `${OP.x + 1.5}%` }}>operação</span>
      <span className="organo-escudo-rotulo" style={{ left: `${OP.x + OP.w - 1.5}%` }}><ShieldCheck size={13} /> guardrails</span>
      <span className="organo-zona lab" style={{ left: `${ENG.x + 1.5}%` }}>engenharia</span>
      <span className="organo-zona obs" style={{ left: `${OBS.x + OBS.w / 2}%` }}>observabilidade</span>
      <a className="organo-langfuse" href="http://localhost:3000" target="_blank" rel="noreferrer"
        style={{ left: `${OBS.x + OBS.w / 2}%`, top: "29%" }} title="Abrir o Langfuse local">
        <img src="/langfuse.svg" alt="" width={46} height={46} />
        <b>Langfuse</b>
        <ul>
          <li>traces</li><li>notas</li><li>custos</li>
        </ul>
      </a>
      <span className="organo-ponte" style={{ left: `${(OP.x + OP.w + OBS.x) / 2}%`, top: "26.5%" }}>grava</span>
      <span className="organo-ponte" style={{ left: `${(OBS.x + OBS.w + ENG.x) / 2}%`, top: "26.5%" }}>lê</span>
      <span className="organo-ponte" style={{ left: `${(OP.x + OP.w + ENG.x) / 2}%`, top: "71%" }}>PR do Dev</span>

      {Object.entries(POS).map(([id, p]) => {
        const f = fichas[id];
        if (!f) return null;
        const uso = usoDe(custos, (k) => k.startsWith(`${f.nome} · `));
        const eng = f.area === "engenharia";
        return (
          <button key={id} className={`organo-no c-${id}${eng ? " compacto" : ""}${sel === id ? " ativo" : ""}`}
            style={{ left: `${p.x}%`, top: `${p.y}%` }} onClick={() => escolher(id)} aria-pressed={sel === id}>
            <Avatar ator={id as Ator} tamanho={eng ? 38 : id === "executivo" ? 58 : 50} vivo={sel === id} />
            <span className="organo-texto">
              <b>{NOME_CURTO[id]}</b>
              <small>{PAPEL[id]}{eng ? "" : ` · ${f.modos.map((m) => m.codigo === "analista" ? "A" : m.codigo).join(" ")}`}</small>
            </span>
            <em>{fmtInt(uso.execucoes)} {eng ? "exec." : uso.execucoes === 1 ? "execução" : "execuções"}</em>
          </button>
        );
      })}
      <div className="organo-pessoa" style={{ left: `${POS.executivo.x}%`, top: "74%" }}>
        <Hand size={14} /> pessoa por exceção
      </div>
      <div className="organo-pessoa aprova" style={{ left: `${ENG.x + ENG.w / 2}%`, top: "91%" }}>
        <UserCheck size={14} /> pessoa aprova cada proposta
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
          <small>{ficha.nome} <span className={`area-tag ${ficha.area || "operacao"}`}>{AREA[ficha.area || "operacao"]}</span></small>
          <h2>{ficha.objetivo}</h2>
          <div className="ficha-links">
            <button className="link" onClick={() => abrir(`Persona · ${NOME_CURTO[ficha.id]}`, ficha.persona)}>
              <UserRound size={13} /> ler a persona
            </button>
            {ficha.area === "engenharia" && (
              <a className="link" href="#/engenharia"><GitPullRequest size={13} /> ver rodadas, red team e PRs</a>
            )}
          </div>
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
          <CartaoModo key={m.codigo + m.titulo} modo={m} i={i} uso={usoDe(custos, (k) => k === `${ficha.nome} · ${m.etapa || m.codigo}`)}
            abrir={() => abrir(`${m.codigo === "analista" ? "Analista" : m.codigo} · ${m.titulo}`, m.prompt, m.arquivo_prompt)} />
        ))}
        {ficha.area === "engenharia" && <UltimasRodadas agente={ficha.id} i={ficha.modos.length} />}
      </div>
    </section>
  );
}

// o que o agente de engenharia já entregou: as rodadas do painel /engenharia (mesmo registro dos casos)
function UltimasRodadas({ agente, i }: { agente: string; i: number }) {
  const painel = useDados(() => get<Painel>("/engenharia"));
  const rodadas = (painel.dados?.rodadas || []).filter((r) => r.agente === agente).slice(0, 4);
  return (
    <article className="modo-v2 rodadas-v2" style={{ ["--i" as any]: i }}>
      <header>
        <span className="modo-codigo"><GitPullRequest size={17} /></span>
        <h4>O que já entregou</h4>
      </header>
      {painel.carregando ? <p className="rodadas-vazio">carregando…</p> : !rodadas.length ? <p className="rodadas-vazio">ainda não rodou</p> : (
        <ul className="rodadas-lista">
          {rodadas.map((r) => {
            const [rotulo, tom] = STATUS_RODADA[r.status] || [r.status, "neutro" as const];
            const titulo = r.agente === "dev" ? (r.modo === "prompt" ? "ajuste do prompt do J1" : "regras do guardrail")
              : r.agente === "sec" ? `${r.ataques_testados ?? 0} ataques, ${r.passaram_nas_regras ?? 0} passaram`
              : `${r.achados.length} achado(s), ${r.propostas.length} proposta(s)`;
            return (
              <li key={r.arquivo}>
                <div><b>{titulo}</b><small>{fmtData(r.gerado_em, true)}</small></div>
                <Etiqueta tom={tom}>{rotulo}</Etiqueta>
              </li>
            );
          })}
        </ul>
      )}
      <footer>
        <span>proposta só entra com aprovação</span>
        <a className="link" href="#/engenharia"><GitPullRequest size={13} /> ver tudo</a>
      </footer>
    </article>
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
              const Icone = F?.icone || ICONE_ENG[t] || Wrench;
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
