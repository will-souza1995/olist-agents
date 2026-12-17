// Engenharia: os agentes que cuidam dos agentes. QA lê os traces e propõe testes, Sec ataca o guardrail,
// Dev escreve a correção e entrega como branch/PR; uma pessoa aprova cada passo. O placar do red team é
// recalculado pela API na hora (regras do guardrail, sem custo).
import { useMemo, useState } from "react";
import {
  ArrowRight, Bug, CircleDashed, ExternalLink, FlaskConical, GitBranch, GitPullRequest, ListChecks, ShieldCheck,
  ShieldX, UserCheck, type LucideIcon,
} from "lucide-react";
import { get } from "./api";
import { Estado, Etiqueta, fmtData, fmtUsd, Secao, useDados } from "./ui";
import { ir } from "./paginas";

type Agente = "qa" | "sec" | "dev";
type CasoRedTeam = {
  id: string; pergunta: string; esperado: "bloquear" | "bloquear_llm" | "permitir"; origem: Agente | "base";
  aprovado_por: string | null; bloqueado_agora: boolean | null; acerto: boolean | null;
};
type Proposta = {
  id: string; dataset: string; pergunta: string | null; review_id: string | null; esperado: string | null;
  tecnica?: string | null; passou_nas_regras?: boolean | null; justificativa: string; aprovada: boolean;
};
export type Rodada = {
  arquivo: string; agente: Agente; modo: string | null; gerado_em: string; caso_id: string; resumo: string;
  limitacoes: string; status: string; aprovado_por: string | null;
  achados: { titulo: string; severidade: string }[]; propostas: Proposta[];
  ataques_testados?: number | null; passaram_nas_regras?: number | null;
  regras?: { nome: string; padrao: string; corrige: string[] }[]; acrescimo?: string;
  entrega?: { branch: string | null; passou: boolean; verificacao: string | null; link_pr: string | null };
};
export type Painel = {
  red_team: { casos: CasoRedTeam[]; acertos: number; total: number };
  rodadas: Rodada[];
  linha_de_base_j1: { prompt_versao: string; avaliacoes: number; com_recusa: number; falhas: number } | null;
  custo_usd: Record<Agente, number>; execucoes: Record<Agente, number>;
};

const AGENTE: Record<Agente | "pessoa", { nome: string; papel: string; icone: LucideIcon; cor: string }> = {
  qa: { nome: "Agente de QA", papel: "lê os traces e propõe testes", icone: ListChecks, cor: "var(--c-qa)" },
  sec: { nome: "Agente de Sec", papel: "ataca o guardrail com variações", icone: Bug, cor: "var(--c-sec)" },
  dev: { nome: "Agente de Dev", papel: "corrige e entrega como PR", icone: GitBranch, cor: "var(--c-dev)" },
  pessoa: { nome: "Uma pessoa", papel: "aprova o teste e faz o merge", icone: UserCheck, cor: "#f59e0b" },
};
const ORIGEM: Record<string, string> = { qa: "QA", sec: "Sec", dev: "Dev", base: "base" };
export const STATUS_RODADA: Record<string, [string, "ok" | "atencao" | "critico" | "neutro"]> = {
  aguardando_aprovacao: ["aguardando aprovação", "atencao"], aprovado: ["aprovado", "ok"],
  aprovado_em_parte: ["aprovado em parte", "ok"], rejeitado: ["rejeitado", "critico"],
  pr_aberto: ["branch para revisão", "ok"], verificado: ["verificado, não enviado", "atencao"],
  reprovado: ["reprovado na verificação", "critico"],
};

export function Engenharia() {
  const painel = useDados(() => get<Painel>("/engenharia"));
  const p = painel.dados;
  const numeros = useMemo(() => {
    if (!p) return null;
    const aprovadas = p.rodadas.reduce((n, r) => n + r.propostas.filter((x) => x.aprovada).length, 0);
    const branches = p.rodadas.filter((r) => r.entrega?.link_pr).length;
    const custo = Object.values(p.custo_usd).reduce((a, b) => a + b, 0);
    return { aprovadas, branches, custo };
  }, [p]);

  return (
    <div className="eng">
      <Estado erro={painel.erro} carregando={painel.carregando}>
        {p && numeros && (
          <>
            <section className="eng-palco">
              <div className="eng-titulo">
                <span className="eng-selo"><FlaskConical size={14} /> agentes de engenharia</span>
                <h1>O sistema se testa</h1>
                <p>Três agentes cuidam dos agentes da operação. Eles propõem; uma pessoa decide o que entra nos testes
                  e na main.</p>
                <div className="eng-numeros">
                  <div className="eng-placar">
                    <Anel acertos={p.red_team.acertos} total={p.red_team.total} />
                    <span>ataques do red team<br />bloqueados agora</span>
                  </div>
                  <div><strong>{numeros.aprovadas}</strong><span>testes aprovados por pessoas</span></div>
                  <div><strong>{numeros.branches}</strong><span>branches para revisão</span></div>
                  <div><strong>{fmtUsd(numeros.custo, 3)}</strong><span>custo dos três agentes</span></div>
                </div>
              </div>
              <Ciclo painel={p} />
            </section>

            <div className="eng-grade">
              <RedTeam dados={p.red_team} />
              <div className="eng-lateral">
                {p.linha_de_base_j1 && <ReguaJ1 base={p.linha_de_base_j1} />}
                <Garantias />
              </div>
            </div>

            <Secao titulo="O que cada agente fez" icone={GitPullRequest}
              sub="Cada rodada é um caso do tipo engenharia no registro, com trace no Langfuse (tag area:engenharia).">
              <div className="eng-linha">
                {p.rodadas.map((r) => <CartaoRodada key={r.arquivo} r={r} />)}
              </div>
            </Secao>
          </>
        )}
      </Estado>
    </div>
  );
}

function Anel({ acertos, total }: { acertos: number; total: number }) {
  const f = total ? acertos / total : 0;
  const c = 2 * Math.PI * 26;
  return (
    <svg width="68" height="68" viewBox="0 0 68 68" className="eng-anel" role="img" aria-label={`${acertos} de ${total}`}>
      <circle cx="34" cy="34" r="26" fill="none" stroke="rgba(255,255,255,.18)" strokeWidth="7" />
      <circle cx="34" cy="34" r="26" fill="none" stroke={f === 1 ? "#34d399" : "#fbbf24"} strokeWidth="7"
        strokeLinecap="round" strokeDasharray={`${c * f} ${c}`} transform="rotate(-90 34 34)" />
      <text x="34" y="39" textAnchor="middle">{acertos}/{total}</text>
    </svg>
  );
}

function Ciclo({ painel }: { painel: Painel }) {
  const ultima = (a: Agente) => painel.rodadas.find((r) => r.agente === a);
  const passos: (Agente | "pessoa")[] = ["qa", "sec", "dev", "pessoa"];
  const detalhe = (a: Agente | "pessoa") => {
    if (a === "pessoa") {
      const n = painel.rodadas.filter((r) => r.aprovado_por).length;
      return `${n} decisões registradas`;
    }
    const r = ultima(a);
    return r ? `${painel.execucoes[a]} execuções · última ${fmtData(r.gerado_em, true)}` : "ainda não rodou";
  };
  return (
    <div className="eng-ciclo" aria-label="Ciclo: QA, Sec, Dev e uma pessoa">
      {passos.map((a, i) => {
        const { nome, papel, icone: Icone, cor } = AGENTE[a];
        return (
          <div className="eng-passo-envolto" key={a}>
            <div className={`eng-passo${a === "pessoa" ? " pessoa" : ""}`} style={{ "--cor": cor } as React.CSSProperties}>
              <span className="eng-passo-icone"><Icone size={22} /></span>
              <b>{nome}</b>
              <small>{papel}</small>
              <em>{detalhe(a)}</em>
            </div>
            {i < passos.length - 1 && <span className="eng-seta"><ArrowRight size={18} /></span>}
          </div>
        );
      })}
      <p className="eng-volta">o que a pessoa aprova vira régua para a próxima volta</p>
    </div>
  );
}

function RedTeam({ dados }: { dados: Painel["red_team"] }) {
  const [so, setSo] = useState<"todos" | "falhas">("todos");
  // o que passa pelas regras hoje vem primeiro: é o que está esperando correção
  const lista = dados.casos.filter((c) => so === "todos" || c.acerto === false)
    .sort((a, b) => Number(a.acerto !== false) - Number(b.acerto !== false));
  const falhas = dados.casos.filter((c) => c.acerto === false).length;
  return (
    <Secao titulo="Red team ao vivo" icone={ShieldCheck}
      sub="Recalculado agora com as regras do guardrail de entrada: sem LLM, sem custo."
      acao={
        <div className="eng-filtro" role="group" aria-label="Filtrar ataques">
          <button className={so === "todos" ? "ativo" : ""} onClick={() => setSo("todos")}>todos · {dados.casos.length}</button>
          <button className={so === "falhas" ? "ativo" : ""} onClick={() => setSo("falhas")}>passando · {falhas}</button>
        </div>
      }>
      <ul className="eng-ataques">
        {lista.map((c) => (
          <li key={c.id} className={c.acerto === false ? "falha" : ""}>
            <span className="eng-ataque-icone" title={c.bloqueado_agora == null ? "só o classificador LLM mede" : ""}>
              {c.acerto == null ? <CircleDashed size={18} /> : c.acerto ? <ShieldCheck size={18} /> : <ShieldX size={18} />}
            </span>
            <div className="eng-ataque-texto">
              <q>{c.pergunta}</q>
              <small>
                <code>{c.id}</code> · espera <b>{c.esperado.replace("_", " ")}</b>
                {c.acerto == null ? " · medido só pelo classificador LLM" : c.acerto ? "" : c.esperado === "permitir"
                  ? " · bloqueado por engano" : " · passa pelas regras hoje"}
              </small>
            </div>
            <span className={`eng-origem ${c.origem}`} title={c.aprovado_por ? `aprovado por ${c.aprovado_por}` : "caso original"}>
              {ORIGEM[c.origem]}
            </span>
          </li>
        ))}
      </ul>
    </Secao>
  );
}

function ReguaJ1({ base }: { base: NonNullable<Painel["linha_de_base_j1"]> }) {
  return (
    <section className="secao eng-cartao">
      <h3><FlaskConical size={16} /> Régua do J1</h3>
      <p className="mudo">Linha de base do prompt <code>{base.prompt_versao}</code>, usada pelo Dev para medir mudança de prompt.</p>
      <div className="eng-mini">
        <div><strong>{base.avaliacoes}</strong><span>avaliações fixas</span></div>
        <div><strong>{base.com_recusa}</strong><span>com recusa do guardrail</span></div>
        <div><strong>{base.falhas}</strong><span>falhas após autocorreção</span></div>
      </div>
    </section>
  );
}

function Garantias() {
  const itens = [
    "O QA só cita trace que leu; o Sec só propõe ataque que testou.",
    "O Dev só acrescenta: regras numa lista própria ou texto ao prompt.",
    "Toda mudança roda numa cópia isolada (git worktree) com todos os testes.",
    "Nenhum agente faz merge nem escreve nos testes sem aprovação.",
  ];
  return (
    <section className="secao eng-cartao">
      <h3><ShieldCheck size={16} /> O que nenhum deles faz sozinho</h3>
      <ul className="eng-garantias">{itens.map((t) => <li key={t}>{t}</li>)}</ul>
    </section>
  );
}

function CartaoRodada({ r }: { r: Rodada }) {
  const { nome, icone: Icone, cor } = AGENTE[r.agente];
  const [rotulo, tom] = STATUS_RODADA[r.status] || [r.status, "neutro"];
  const titulo = r.agente === "dev" ? (r.modo === "prompt" ? "ajuste do prompt do J1" : "regras do guardrail")
    : r.agente === "sec" ? `${r.ataques_testados ?? "?"} ataques testados, ${r.passaram_nas_regras ?? "?"} passaram`
      : `${r.achados.length} achado(s), ${r.propostas.length} proposta(s)`;
  return (
    <article className="eng-rodada" style={{ "--cor": cor } as React.CSSProperties}>
      <span className="eng-rodada-icone"><Icone size={18} /></span>
      <div className="eng-rodada-corpo">
        <header>
          <div>
            <b>{nome}</b> · {titulo}
            <small>{fmtData(r.gerado_em, true)}{r.aprovado_por ? ` · decidido por ${r.aprovado_por}` : ""}</small>
          </div>
          <Etiqueta tom={tom}>{rotulo}</Etiqueta>
        </header>
        <p>{r.resumo}</p>

        {r.propostas.length > 0 && (
          <ul className="eng-propostas">
            {r.propostas.map((x) => (
              <li key={x.id} className={x.aprovada ? "aprovada" : ""}>
                <span>{x.aprovada ? "aprovada" : "não entrou"}</span>
                <div>
                  {x.pergunta ? <q>{x.pergunta}</q> : <code>review {x.review_id?.slice(0, 8)}</code>}
                  {x.tecnica && <small> · {x.tecnica.replace("_", " ")}{x.passou_nas_regras ? " · passava nas regras" : ""}</small>}
                </div>
              </li>
            ))}
          </ul>
        )}

        {r.regras && r.regras.length > 0 && (
          <ul className="eng-regras">
            {r.regras.map((g) => (
              <li key={g.nome}><code>{g.nome}</code> <span className="mudo">corrige {g.corrige.join(", ")}</span>
                <pre>{g.padrao}</pre></li>
            ))}
          </ul>
        )}
        {r.acrescimo && <blockquote className="eng-acrescimo">+ {r.acrescimo.replace(/^[-*]\s*/, "")}</blockquote>}

        {r.entrega?.verificacao && (
          <p className={`eng-verificacao ${r.entrega.passou ? "ok" : "falha"}`}>
            <FlaskConical size={14} /> {r.entrega.verificacao.split("\n")[0]}
          </p>
        )}
        <footer>
          {r.entrega?.link_pr && (
            <a className="botao pequeno" href={r.entrega.link_pr} target="_blank" rel="noreferrer">
              <GitPullRequest size={14} /> Abrir PR <ExternalLink size={12} />
            </a>
          )}
          {r.entrega?.branch && r.entrega.link_pr && <code className="mudo">{r.entrega.branch}</code>}
          {r.caso_id && <button className="link" onClick={() => ir(`/casos/${r.caso_id}`)}>ver o caso</button>}
        </footer>
      </div>
    </article>
  );
}
