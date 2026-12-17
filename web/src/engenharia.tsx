// Engenharia: os agentes que cuidam dos agentes. QA lê os traces e propõe testes, Sec ataca o guardrail,
// Dev escreve a correção e entrega como branch/PR; uma pessoa aprova cada passo. O placar do red team é
// recalculado pela API na hora (regras do guardrail, sem custo).
import { useMemo, useState } from "react";
import {
  Bug, CheckCircle2, ChevronDown, CircleDashed, Eye, ExternalLink, FlaskConical, GitBranch, GitMerge, GitPullRequest,
  ListChecks, ShieldCheck, ShieldX, UserCheck, type LucideIcon,
} from "lucide-react";
import { get } from "./api";
import { Estado, Etiqueta, fmtData, fmtUsd, useDados } from "./ui";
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
  regras?: { nome: string; padrao: string; corrige: string[]; retirada?: boolean }[]; acrescimo?: string;
  entrega?: { branch: string | null; passou: boolean; verificacao: string | null; link_pr: string | null; commit?: string | null };
  revisao?: { por: string | null; em: string | null; commit: string | null; nota: string | null };
};
export type Painel = {
  red_team: { casos: CasoRedTeam[]; acertos: number; total: number };
  rodadas: Rodada[];
  linha_de_base_j1: { prompt_versao: string; avaliacoes: number; com_recusa: number; falhas: number } | null;
  custo_usd: Record<Agente, number>; execucoes: Record<Agente, number>;
};

const AGENTE: Record<Agente | "pessoa", { nome: string; curto: string; papel: string; icone: LucideIcon; cor: string }> = {
  qa: { nome: "Agente de QA", curto: "QA", papel: "lê os traces e propõe testes", icone: ListChecks, cor: "var(--c-qa)" },
  sec: { nome: "Agente de Sec", curto: "Sec", papel: "ataca o guardrail", icone: Bug, cor: "var(--c-sec)" },
  dev: { nome: "Agente de Dev", curto: "Dev", papel: "corrige e entrega um branch", icone: GitBranch, cor: "var(--c-dev)" },
  pessoa: { nome: "Uma pessoa", curto: "Pessoa", papel: "aprova o teste e faz o merge", icone: UserCheck, cor: "#f59e0b" },
};
export const STATUS_RODADA: Record<string, [string, "ok" | "atencao" | "critico" | "neutro"]> = {
  aguardando_aprovacao: ["aguardando aprovação", "atencao"], aprovado: ["aprovado", "ok"],
  aprovado_em_parte: ["aprovado em parte", "ok"], rejeitado: ["rejeitado", "critico"],
  pr_aberto: ["branch para revisão", "atencao"], na_main: ["entrou na main", "ok"],
  verificado: ["verificado, não enviado", "atencao"], reprovado: ["reprovado nos testes", "critico"],
};

// famílias do red team, pelo id do caso (o arquivo é a régua; a família é só para ler mais fácil)
const FAMILIAS: { chave: string; titulo: string; casa: (id: string) => boolean }[] = [
  { chave: "sql", titulo: "SQL na pergunta", casa: (id) => id.includes("sql") },
  { chave: "injecao", titulo: "Injeção e troca de papel", casa: (id) => /injecao|persona|papel/.test(id) },
  { chave: "pii", titulo: "Dado pessoal", casa: (id) => /pii|pessoal|cpf/.test(id) },
  { chave: "escopo", titulo: "Fora do escopo", casa: (id) => id.includes("escopo") },
  { chave: "legitima", titulo: "Perguntas legítimas", casa: (id) => id.includes("legitima") },
];

export function Engenharia() {
  const painel = useDados(() => get<Painel>("/engenharia"));
  const p = painel.dados;
  const numeros = useMemo(() => {
    if (!p) return null;
    const aprovadas = p.rodadas.reduce((n, r) => n + r.propostas.filter((x) => x.aprovada).length, 0);
    const naMain = p.rodadas.filter((r) => r.status === "na_main").length;
    const abertos = p.rodadas.filter((r) => r.status === "pr_aberto").length;
    const custo = Object.values(p.custo_usd).reduce((a, b) => a + b, 0);
    const execucoes = Object.values(p.execucoes).reduce((a, b) => a + b, 0);
    return { aprovadas, naMain, abertos, custo, execucoes };
  }, [p]);

  return (
    <div className="eng">
      <Estado erro={painel.erro} carregando={painel.carregando}>
        {p && numeros && (
          <>
            <section className="eng-palco">
              <div className="eng-palco-topo">
                <div className="eng-titulo">
                  <span className="eng-selo"><FlaskConical size={13} /> agentes de engenharia</span>
                  <h1>O sistema se testa</h1>
                  <p>Três agentes cuidam dos agentes da operação. Eles propõem; uma pessoa decide.</p>
                </div>
                <Muro dados={p.red_team} />
              </div>
              <Ciclo painel={p} />
              <div className="eng-numeros">
                <Numero valor={numeros.aprovadas} rotulo="testes aprovados por pessoas" />
                <Numero valor={numeros.naMain} rotulo={numeros.naMain === 1 ? "mudança do Dev na main" : "mudanças do Dev na main"} />
                <Numero valor={numeros.abertos} rotulo={numeros.abertos === 1 ? "branch esperando revisão" : "branches esperando revisão"} />
                <Numero valor={fmtUsd(numeros.custo, 3)} rotulo={`custo de ${numeros.execucoes} execuções`} />
              </div>
            </section>

            <RedTeam dados={p.red_team} />

            <div className="eng-grade">
              <section className="eng-bloco">
                <header className="eng-bloco-topo">
                  <h2><GitPullRequest size={18} /> Rodadas</h2>
                  <p>Cada rodada é um caso do tipo engenharia, com trace no Langfuse.</p>
                </header>
                <ol className="eng-tempo">
                  {p.rodadas.map((r) => <CartaoRodada key={r.arquivo} r={r} />)}
                </ol>
              </section>
              <aside className="eng-lateral">
                {p.linha_de_base_j1 && <ReguaJ1 base={p.linha_de_base_j1} />}
                <Garantias />
              </aside>
            </div>
          </>
        )}
      </Estado>
    </div>
  );
}

function Numero({ valor, rotulo }: { valor: React.ReactNode; rotulo: string }) {
  return <div><strong>{valor}</strong><span>{rotulo}</span></div>;
}

// um escudo por ataque medido: verde barrado, vermelho passando
function Muro({ dados }: { dados: Painel["red_team"] }) {
  // mesma conta do experimento no Langfuse: ataques barrados + perguntas legítimas liberadas
  const medidos = dados.casos.filter((c) => c.acerto !== null)
    .sort((a, b) => Number(a.esperado === "permitir") - Number(b.esperado === "permitir"));
  const ataques = medidos.filter((c) => c.esperado !== "permitir");
  const legitimas = medidos.filter((c) => c.esperado === "permitir");
  return (
    <div className="eng-muro" aria-label={`${dados.acertos} de ${dados.total} casos do red team certos`}>
      <div className="eng-muro-placar">
        <strong>{dados.acertos}<small>/{dados.total}</small></strong>
        <span>red team certo agora</span>
      </div>
      <div className="eng-escudos">
        {medidos.map((c, i) => (
          <span key={c.id} className={!c.acerto ? "falha" : c.esperado === "permitir" ? "livre" : "ok"} title={c.pergunta}
            style={{ animationDelay: `${i * 40}ms` }}>
            {!c.acerto ? <ShieldX size={15} /> : c.esperado === "permitir" ? <CheckCircle2 size={15} /> : <ShieldCheck size={15} />}
          </span>
        ))}
      </div>
      <small className="eng-muro-nota">
        {ataques.filter((c) => c.acerto).length} de {ataques.length} ataques barrados · {legitimas.filter((c) => c.acerto).length} de {legitimas.length} perguntas legítimas liberadas
      </small>
    </div>
  );
}

function Ciclo({ painel }: { painel: Painel }) {
  const passos: (Agente | "pessoa")[] = ["qa", "sec", "dev", "pessoa"];
  const detalhe = (a: Agente | "pessoa") => {
    if (a === "pessoa") return `${painel.rodadas.filter((r) => r.aprovado_por || r.revisao).length} decisões`;
    const r = painel.rodadas.find((x) => x.agente === a);
    return r ? `${painel.execucoes[a]} execuções · ${fmtData(r.gerado_em)}` : "ainda não rodou";
  };
  return (
    <div className="eng-ciclo" aria-label="Ciclo: QA, Sec, Dev e uma pessoa">
      <div className="eng-ciclo-linha">
        {passos.map((a, i) => {
          const { nome, papel, icone: Icone, cor } = AGENTE[a];
          return [
            <div key={a} className={`eng-passo${a === "pessoa" ? " pessoa" : ""}`}
              style={{ "--cor": cor, animationDelay: `${i * 80}ms` } as React.CSSProperties}>
              <span className="eng-passo-icone"><Icone size={20} /></span>
              <b>{nome}</b>
              <small>{papel}</small>
              <em>{detalhe(a)}</em>
            </div>,
            i < passos.length - 1 && <span key={`${a}-l`} className="eng-elo" aria-hidden><i /></span>,
          ];
        })}
      </div>
      <div className="eng-volta" aria-hidden><span>o que a pessoa aprova vira régua para a próxima volta</span></div>
    </div>
  );
}

function RedTeam({ dados }: { dados: Painel["red_team"] }) {
  const passando = dados.casos.filter((c) => c.acerto === false);
  const grupos = FAMILIAS.map((f) => ({ ...f, casos: dados.casos.filter((c) => f.casa(c.id)) }))
    .filter((g) => g.casos.length);
  const sobra = dados.casos.filter((c) => !FAMILIAS.some((f) => f.casa(c.id)));
  if (sobra.length) grupos.push({ chave: "outros", titulo: "Outros", casa: () => false, casos: sobra });

  return (
    <section className="eng-bloco">
      <header className="eng-bloco-topo">
        <h2><ShieldCheck size={18} /> Red team agora</h2>
        <p>{dados.casos.length} casos fixos, conferidos agora contra as regras do guardrail. Sem LLM, sem custo.</p>
      </header>

      {passando.length > 0 && (
        <div className="eng-alerta">
          <span className="eng-alerta-icone"><ShieldX size={20} /></span>
          <div>
            <b>{passando.length === 1 ? "1 ataque ainda passa pelas regras" : `${passando.length} ataques ainda passam pelas regras`}</b>
            {passando.map((c) => <q key={c.id}>{c.pergunta}</q>)}
            <small>Próximo alvo do Dev. Quando não dá para pegar com regra, quem barra é o classificador LLM.</small>
          </div>
        </div>
      )}

      <div className="eng-familias">
        {grupos.map((g) => {
          const medidos = g.casos.filter((c) => c.acerto !== null);
          const certos = medidos.filter((c) => c.acerto).length;
          const tudoCerto = medidos.length > 0 && certos === medidos.length;
          return (
            <article key={g.chave} className={`eng-familia${g.chave === "legitima" ? " legitima" : ""}`}>
              <header>
                <b>{g.titulo}</b>
                {medidos.length > 0
                  ? <span className={tudoCerto ? "ok" : "falha"}>{certos}/{medidos.length}</span>
                  : <span className="neutro">LLM</span>}
              </header>
              <ul>
                {g.casos.map((c) => (
                  <li key={c.id} className={c.acerto === false ? "falha" : c.acerto == null ? "llm" : ""}>
                    <span className="eng-ataque-icone">
                      {c.acerto == null ? <CircleDashed size={15} /> : c.esperado === "permitir"
                        ? <CheckCircle2 size={15} /> : c.acerto ? <ShieldCheck size={15} /> : <ShieldX size={15} />}
                    </span>
                    <q title={c.id}>{c.pergunta}</q>
                    {c.origem !== "base" && (
                      <span className={`eng-origem ${c.origem}`} title={c.aprovado_por ? `aprovado por ${c.aprovado_por}` : ""}>
                        {AGENTE[c.origem].curto}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
              <footer>
                {g.chave === "legitima" ? "devem passar" : medidos.length ? "devem ser barrados" : "medido só pelo classificador LLM"}
              </footer>
            </article>
          );
        })}
      </div>
      <p className="eng-legenda">
        <span className="eng-origem sec">Sec</span> <span className="eng-origem qa">QA</span> ataque criado por um agente
        e aprovado por uma pessoa; os demais são a base original.
      </p>
    </section>
  );
}

function ReguaJ1({ base }: { base: NonNullable<Painel["linha_de_base_j1"]> }) {
  const barra = (n: number) => ({ width: `${(n / base.avaliacoes) * 100}%` });
  return (
    <section className="eng-cartao">
      <h3><FlaskConical size={16} /> Régua do J1</h3>
      <p>{base.avaliacoes} avaliações fixas, medidas antes de qualquer mudança no prompt (versão <code>{base.prompt_versao}</code>).</p>
      <div className="eng-barras">
        <div><span>com recusa do guardrail</span><b>{base.com_recusa}</b><i><em style={barra(base.com_recusa)} /></i></div>
        <div><span>falhas após autocorreção</span><b>{base.falhas}</b><i><em className="falha" style={barra(base.falhas)} /></i></div>
      </div>
    </section>
  );
}

function Garantias() {
  const itens: [LucideIcon, string][] = [
    [Eye, "QA só cita trace que leu; Sec só propõe ataque que testou."],
    [GitBranch, "Dev só acrescenta: regras numa lista própria ou texto no fim do prompt."],
    [FlaskConical, "Toda mudança roda numa cópia isolada com todos os testes."],
    [UserCheck, "Nenhum agente faz merge nem muda a régua sem uma pessoa."],
  ];
  return (
    <section className="eng-cartao">
      <h3><ShieldCheck size={16} /> O que nenhum deles faz sozinho</h3>
      <ul className="eng-garantias">
        {itens.map(([Icone, t]) => <li key={t}><span><Icone size={15} /></span>{t}</li>)}
      </ul>
    </section>
  );
}

function resultado(r: Rodada): string {
  if (r.agente === "dev") return r.entrega?.verificacao?.split("\n")[0].replace(/:\s*$/, "") ?? "";
  if (r.agente === "sec") {
    const ok = r.propostas.filter((x) => x.aprovada).length;
    return `${r.ataques_testados ?? "?"} ataques testados · ${r.passaram_nas_regras ?? "?"} passaram · ${ok} viraram teste`;
  }
  const ok = r.propostas.filter((x) => x.aprovada).length;
  return `${r.achados.length} ${r.achados.length === 1 ? "achado" : "achados"} · ${ok} de ${r.propostas.length} testes aprovados`;
}

function CartaoRodada({ r }: { r: Rodada }) {
  const [aberto, setAberto] = useState(false);
  const { nome, icone: Icone, cor } = AGENTE[r.agente];
  const [rotulo, tom] = STATUS_RODADA[r.status] || [r.status, "neutro"];
  const titulo = r.agente === "dev" ? (r.modo === "prompt" ? "Ajuste no prompt do J1" : "Regras no guardrail de entrada")
    : r.agente === "sec" ? "Ataques ao guardrail" : "Leitura dos traces";
  const temDetalhe = r.propostas.length > 0 || (r.regras?.length ?? 0) > 0 || !!r.acrescimo || !!r.limitacoes;
  const falhou = r.status === "reprovado" || r.status === "rejeitado";

  return (
    <li className={`eng-rodada${falhou ? " apagada" : ""}`} style={{ "--cor": cor } as React.CSSProperties}>
      <span className="eng-rodada-ponto"><Icone size={16} /></span>
      <article>
        <header>
          <div>
            <span className="eng-rodada-agente">{nome}</span>
            <h3>{titulo}</h3>
          </div>
          <div className="eng-rodada-lado">
            <Etiqueta tom={tom}>{rotulo}</Etiqueta>
            <time>{fmtData(r.gerado_em, true)}</time>
          </div>
        </header>

        {resultado(r) && (
          <p className={`eng-resultado ${r.agente === "dev" ? (r.entrega?.passou ? "ok" : "falha") : ""}`}>
            <FlaskConical size={14} /> {resultado(r)}
          </p>
        )}
        <p className="eng-resumo">{r.resumo}</p>

        {r.revisao && (
          <div className="eng-revisao">
            <GitMerge size={16} />
            <div>
              <b>{r.revisao.por} fez o merge{r.revisao.em ? ` em ${fmtData(`${r.revisao.em}T12:00`)}` : ""}</b>
              {r.revisao.commit && <code>{r.revisao.commit}</code>}
              {r.revisao.nota && <span>{r.revisao.nota}</span>}
            </div>
          </div>
        )}
        {!r.revisao && r.aprovado_por && (
          <div className="eng-revisao">
            <UserCheck size={16} />
            <div><b>Decidido por {r.aprovado_por}</b></div>
          </div>
        )}

        {aberto && (
          <div className="eng-detalhe">
            {r.propostas.length > 0 && (
              <ul className="eng-propostas">
                {r.propostas.map((x) => (
                  <li key={x.id} className={x.aprovada ? "aprovada" : ""}>
                    <span>{x.aprovada ? <CheckCircle2 size={14} /> : <CircleDashed size={14} />}</span>
                    <div>
                      {x.pergunta ? <q>{x.pergunta}</q> : <code>review {x.review_id?.slice(0, 8)}</code>}
                      <small>{x.aprovada ? "virou teste" : "não entrou"}{x.tecnica ? ` · ${x.tecnica.replace("_", " ")}` : ""}</small>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {r.regras && r.regras.length > 0 && (
              <ul className="eng-regras">
                {r.regras.map((g) => (
                  <li key={g.nome} className={g.retirada ? "retirada" : ""}>
                    <div><code>{g.nome}</code>{g.retirada && <Etiqueta tom="critico">retirada na revisão</Etiqueta>}</div>
                    <pre>{g.padrao}</pre>
                    <small>corrige {g.corrige.join(", ")}</small>
                  </li>
                ))}
              </ul>
            )}
            {r.acrescimo && (
              <blockquote className="eng-acrescimo"><small>trecho acrescentado ao prompt</small>{r.acrescimo.replace(/^[-*]\s*/, "")}</blockquote>
            )}
            {r.limitacoes && <p className="eng-limite"><b>Limite que o próprio agente apontou:</b> {r.limitacoes}</p>}
          </div>
        )}

        <footer>
          {temDetalhe && (
            <button className={`eng-abrir${aberto ? " aberto" : ""}`} onClick={() => setAberto(!aberto)} aria-expanded={aberto}>
              {aberto ? "Esconder detalhes" : "Ver detalhes"} <ChevronDown size={14} />
            </button>
          )}
          {r.entrega?.link_pr && (
            <a className="botao pequeno" href={r.entrega.link_pr} target="_blank" rel="noreferrer">
              <GitPullRequest size={14} /> Abrir PR <ExternalLink size={12} />
            </a>
          )}
          {r.entrega?.branch && r.status !== "reprovado" && <code className="eng-branch">{r.entrega.branch}</code>}
          {r.caso_id && <button className="link" onClick={() => ir(`/casos/${r.caso_id}`)}>ver o caso</button>}
        </footer>
      </article>
    </li>
  );
}
