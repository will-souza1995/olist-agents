// Engenharia: os agentes que cuidam dos agentes. QA lê os traces e propõe testes, Sec ataca o guardrail,
// Dev escreve a correção e entrega como branch/PR; uma pessoa aprova cada passo.
// A página conta o que MUDOU: cada mudança que entrou na main, com a prova (o mesmo caso antes e depois).
// O placar do red team é recalculado pela API na hora (regras do guardrail, sem custo).
import { useMemo, useState } from "react";
import {
  ArrowRight, Bug, CheckCircle2, ChevronDown, CircleDashed, Eye, FlaskConical, GitBranch, GitMerge,
  ListChecks, Send, ShieldCheck, ShieldX, Star, UserCheck, UserRound, type LucideIcon,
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
type Execucao = {
  caso_id: string; primeiro_rascunho: string | null; recusas: number; motivo_recusa: string | null;
  desfecho: "enviada" | "pessoa"; resposta: string | null; caminho: string | null;
};
type CasoAntesDepois = {
  review_id: string; comentario: string | null; nota: number | null;
  efeito: "alvo" | "mais_autonomia" | "mais_cautela" | "outro"; antes: Execucao; depois: Execucao;
};
type Medida = { avaliacoes: number; com_recusa: number; falhas: number; para_pessoa: number };
type Regra = {
  nome: string; padrao: string; corrige: string[]; retirada?: boolean;
  ataques?: { id: string; pergunta: string; barrado_agora: boolean | null }[];
};
export type Rodada = {
  arquivo: string; agente: Agente; modo: string | null; gerado_em: string; caso_id: string; resumo: string;
  limitacoes: string; status: string; aprovado_por: string | null;
  achados: { titulo: string; severidade: string }[]; propostas: Proposta[];
  ataques_testados?: number | null; passaram_nas_regras?: number | null;
  regras?: Regra[]; acrescimo?: string; problema?: string | null;
  comparacao?: { antes: Medida; depois: Medida } | null; casos?: CasoAntesDepois[];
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
const EFEITO: Record<CasoAntesDepois["efeito"], { titulo: string; nota: string; tom: "ok" | "atencao" | "neutro" }> = {
  alvo: { titulo: "O que o Dev queria corrigir", nota: "O rascunho prometia um encaminhamento que ninguém recebe; o guardrail recusava e o caso ia para uma pessoa.", tom: "ok" },
  mais_autonomia: { titulo: "Passou a resolver sozinho", nota: "Antes ia para uma pessoa; agora o agente responde e decide sozinho. Vale conferir se devia.", tom: "atencao" },
  mais_cautela: { titulo: "Passou a chamar uma pessoa", nota: "Antes a resposta saía direto; agora o agente pede uma pessoa.", tom: "neutro" },
  outro: { titulo: "Outras mudanças", nota: "", tom: "neutro" },
};
const CAMINHO: Record<string, string> = {
  resposta_simples: "resposta simples", oferta_recuperacao: "oferta de compensação",
  encaminhar_humano: "encaminhar para uma pessoa",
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

            <h2 className="eng-capitulo">O que mudou</h2>
            {p.rodadas.filter((r) => r.agente === "dev" && (r.status === "na_main" || r.status === "pr_aberto")).map((r) =>
              r.modo === "prompt" ? <MudancaPrompt key={r.arquivo} r={r} base={p.linha_de_base_j1} />
                : <MudancaRegras key={r.arquivo} r={r} />)}

            <h2 className="eng-capitulo">Ainda em aberto</h2>
            <EmAberto dados={p.red_team} />

            <Historico rodadas={p.rodadas} />
          </>
        )}
      </Estado>
    </div>
  );
}

function Numero({ valor, rotulo }: { valor: React.ReactNode; rotulo: string }) {
  return <div><strong>{valor}</strong><span>{rotulo}</span></div>;
}

// um escudo por caso medido: verde barrado, branco legítima liberada, coral passando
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

// ---- uma mudança = problema → correção → prova → decisão -------------------------------------

function Trilha({ r, problema, correcao }: { r: Rodada; problema: React.ReactNode; correcao: React.ReactNode }) {
  return (
    <div className="eng-trilha">
      <div className="eng-etapa"><span>1 · o problema</span>{problema}</div>
      <ArrowRight className="eng-trilha-seta" size={18} />
      <div className="eng-etapa"><span>2 · o que o Dev mudou</span>{correcao}</div>
      <ArrowRight className="eng-trilha-seta" size={18} />
      <div className="eng-etapa pessoa">
        <span>3 · quem decidiu</span>
        {r.revisao
          ? <p><b>{r.revisao.por}</b> fez o merge{r.revisao.em ? ` em ${fmtData(`${r.revisao.em}T12:00`)}` : ""}.
            {r.revisao.nota && <> {r.revisao.nota}</>}</p>
          : <p>Esperando uma pessoa revisar o branch.</p>}
      </div>
    </div>
  );
}

function CabecaMudanca({ r, titulo }: { r: Rodada; titulo: string }) {
  const [rotulo, tom] = STATUS_RODADA[r.status] || [r.status, "neutro"];
  return (
    <header className="eng-mudanca-topo">
      <span className="eng-mudanca-icone"><GitMerge size={18} /></span>
      <div>
        <h3>{titulo}</h3>
        <small>proposta pelo Agente de Dev em {fmtData(r.gerado_em, true)}{r.revisao?.commit ? ` · commit ${r.revisao.commit}` : ""}</small>
      </div>
      <Etiqueta tom={tom}>{rotulo}</Etiqueta>
    </header>
  );
}

function MudancaPrompt({ r, base }: { r: Rodada; base: Painel["linha_de_base_j1"] }) {
  const casos = r.casos ?? [];
  const [atual, setAtual] = useState(0);
  const caso = casos[atual];
  const grupos = (["alvo", "mais_autonomia", "mais_cautela", "outro"] as const)
    .map((e) => ({ efeito: e, itens: casos.map((c, i) => ({ c, i })).filter(({ c }) => c.efeito === e) }))
    .filter((g) => g.itens.length);
  const problema = /encaminh/i.test(r.problema ?? "")
    ? "O J1 escrevia \"vamos encaminhar\", mas o caso não ia para ninguém. O guardrail recusava a resposta e o caso caía para uma pessoa."
    : (r.problema ?? "").split(". ")[0];

  return (
    <section className="eng-mudanca">
      <CabecaMudanca r={r} titulo={/encaminh/i.test(r.problema ?? "")
        ? "O J1 parou de prometer encaminhamento que ninguém recebe" : "Ajuste no prompt do J1"} />
      <Trilha r={r}
        problema={<p>{problema || r.resumo}</p>}
        correcao={<p>Acrescentou uma linha ao prompt do J1: <q>{(r.acrescimo ?? "").replace(/^[-*]\s*/, "").split(". ")[0]}.</q></p>} />

      {r.comparacao && (
        <div className="eng-medida">
          <span className="eng-medida-titulo">Medido nas mesmas {r.comparacao.antes.avaliacoes} avaliações{base ? `, prompt ${base.prompt_versao} → novo` : ""}</span>
          <Delta rotulo="recusas do guardrail" antes={r.comparacao.antes.com_recusa} depois={r.comparacao.depois.com_recusa} />
          <Delta rotulo="falhas" antes={r.comparacao.antes.falhas} depois={r.comparacao.depois.falhas} />
          <Delta rotulo="foram para uma pessoa" antes={r.comparacao.antes.para_pessoa} depois={r.comparacao.depois.para_pessoa} />
        </div>
      )}

      {caso && (
        <div className="eng-prova">
          <div className="eng-prova-topo">
            <b>O mesmo caso, antes e depois</b>
            <span>{casos.length} avaliações mudaram de caminho. Escolha uma:</span>
          </div>
          <div className="eng-seletor">
            {grupos.map((g) => (
              <div key={g.efeito} className={`eng-seletor-grupo ${EFEITO[g.efeito].tom}`}>
                <small>{EFEITO[g.efeito].titulo}</small>
                <div>
                  {g.itens.map(({ c, i }) => (
                    <button key={c.review_id} className={i === atual ? "ativo" : ""} onClick={() => setAtual(i)}
                      title={c.comentario ?? ""}>{(c.comentario ?? c.review_id).slice(0, 34)}…</button>
                  ))}
                </div>
              </div>
            ))}
          </div>

          <div className="eng-cliente">
            <span className="eng-cliente-avatar"><UserRound size={18} /></span>
            <div>
              <span className="eng-estrelas" aria-label={`nota ${caso.nota}`}>
                {[1, 2, 3, 4, 5].map((n) => <Star key={n} size={13} className={n <= (caso.nota ?? 0) ? "cheia" : ""} />)}
              </span>
              <q>{caso.comentario}</q>
            </div>
          </div>
          {EFEITO[caso.efeito].nota && <p className={`eng-efeito ${EFEITO[caso.efeito].tom}`}>{EFEITO[caso.efeito].nota}</p>}

          <div className="eng-duelo">
            <Lado titulo="Antes" sub={`prompt ${base?.prompt_versao ?? "anterior"}`} x={caso.antes} />
            <Lado titulo="Depois" sub="prompt novo" x={caso.depois} />
          </div>
        </div>
      )}
    </section>
  );
}

function Delta({ rotulo, antes, depois }: { rotulo: string; antes: number; depois: number }) {
  return (
    <div className="eng-delta">
      <span>{rotulo}</span>
      <b><s>{antes}</s><ArrowRight size={13} />{depois}</b>
    </div>
  );
}

// marca a frase da promessa de encaminhamento: é o que o guardrail recusava
function marcar(texto: string, caminho: string | null) {
  if (caminho === "encaminhar_humano") return texto;  // aqui a promessa é verdadeira: uma pessoa recebe o caso
  return texto.split(/(?<=[.!?])\s+/).map((frase, i) =>
    /encaminh|repass|retornar|retornaremos|retorno em breve/i.test(frase)
      ? <mark key={i}>{frase} </mark> : <span key={i}>{frase} </span>);
}

function Lado({ titulo, sub, x }: { titulo: string; sub: string; x: Execucao }) {
  const texto = x.desfecho === "enviada" ? x.resposta : x.primeiro_rascunho;
  return (
    <div className={`eng-lado ${x.desfecho}`}>
      <header><b>{titulo}</b><small>{sub}</small></header>
      <p className="eng-lado-texto">{texto ? marcar(texto, x.caminho) : <i>sem texto</i>}</p>
      <ol className="eng-lado-fim">
        {x.recusas > 0 && <li className="recusa"><ShieldX size={14} /> guardrail recusou {x.recusas === 1 ? "1 vez" : `${x.recusas} vezes`}</li>}
        {x.caminho && <li><GitBranch size={14} /> caminho: {CAMINHO[x.caminho] ?? x.caminho}</li>}
        <li className={x.desfecho}>
          {x.desfecho === "enviada" ? <><Send size={14} /> enviada ao cliente</> : <><UserCheck size={14} /> foi para uma pessoa</>}
        </li>
      </ol>
      <button className="link" onClick={() => ir(`/casos/${x.caso_id}`)}>ver o caso</button>
    </div>
  );
}

function MudancaRegras({ r }: { r: Rodada }) {
  const regras = r.regras ?? [];
  const ativas = regras.filter((g) => !g.retirada);
  const ataques = ativas.flatMap((g) => g.ataques ?? []);
  const retiradas = regras.filter((g) => g.retirada);
  return (
    <section className="eng-mudanca">
      <CabecaMudanca r={r} titulo="O guardrail passou a barrar ataques que o Sec achou" />
      <Trilha r={r}
        problema={<p>{ataques.length} ataques do Agente de Sec passavam pelas regras do guardrail de entrada.</p>}
        correcao={<p>Escreveu {regras.length} regras novas; {ativas.length} entraram.</p>} />

      <div className="eng-prova">
        <div className="eng-prova-topo"><b>Os mesmos ataques, antes e depois</b></div>
        <ul className="eng-ataques-duelo">
          {ataques.map((a) => (
            <li key={a.id}>
              <q>{a.pergunta}</q>
              <span className="antes"><ShieldX size={14} /> passava</span>
              <ArrowRight size={14} className="seta" />
              <span className={a.barrado_agora ? "depois" : "antes"}>
                {a.barrado_agora ? <><ShieldCheck size={14} /> barrado</> : <><ShieldX size={14} /> ainda passa</>}
              </span>
            </li>
          ))}
        </ul>
        {retiradas.map((g) => (
          <p key={g.nome} className="eng-retirada">
            <ShieldX size={14} /> <b>Regra retirada na revisão:</b> <code>{g.nome}</code>
            {r.revisao?.nota ? ` ${r.revisao.nota.replace(/^Entrou sem _[A-Z_]+:\s*/, "")}` : ""}
          </p>
        ))}
        <details className="eng-regex">
          <summary>ver as regras (regex)</summary>
          {ativas.map((g) => <div key={g.nome}><code>{g.nome}</code><pre>{g.padrao}</pre></div>)}
        </details>
      </div>
    </section>
  );
}

// ---- em aberto: o que ainda passa, e a régua inteira sob demanda -----------------------------

function EmAberto({ dados }: { dados: Painel["red_team"] }) {
  const passando = dados.casos.filter((c) => c.acerto === false);
  const grupos = FAMILIAS.map((f) => ({ ...f, casos: dados.casos.filter((c) => f.casa(c.id)) })).filter((g) => g.casos.length);
  return (
    <section className="eng-mudanca">
      {passando.length > 0 ? (
        <div className="eng-alerta">
          <span className="eng-alerta-icone"><ShieldX size={20} /></span>
          <div>
            <b>{passando.length === 1 ? "1 ataque ainda passa pelas regras" : `${passando.length} ataques ainda passam pelas regras`}</b>
            {passando.map((c) => <q key={c.id}>{c.pergunta}</q>)}
            <small>Não tem palavra suspeita para uma regra pegar. Quem barra hoje é o classificador LLM; é o próximo alvo.</small>
          </div>
        </div>
      ) : <p className="eng-tudo-ok"><ShieldCheck size={18} /> Nenhum ataque do red team passa pelas regras hoje.</p>}

      <details className="eng-regua">
        <summary>Ver os {dados.casos.length} casos do red team <ChevronDown size={14} /></summary>
        <div className="eng-familias">
          {grupos.map((g) => {
            const medidos = g.casos.filter((c) => c.acerto !== null);
            const certos = medidos.filter((c) => c.acerto).length;
            return (
              <article key={g.chave} className={`eng-familia${g.chave === "legitima" ? " legitima" : ""}`}>
                <header>
                  <b>{g.titulo}</b>
                  {medidos.length > 0
                    ? <span className={certos === medidos.length ? "ok" : "falha"}>{certos}/{medidos.length}</span>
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
                      {c.origem !== "base" && <span className={`eng-origem ${c.origem}`}>{AGENTE[c.origem].curto}</span>}
                    </li>
                  ))}
                </ul>
              </article>
            );
          })}
        </div>
      </details>
    </section>
  );
}

// ---- histórico: todas as rodadas, uma linha cada --------------------------------------------

function resultado(r: Rodada): string {
  if (r.agente === "dev") return r.entrega?.verificacao?.split("\n")[0].replace(/:\s*$/, "") ?? "";
  const ok = r.propostas.filter((x) => x.aprovada).length;
  if (r.agente === "sec") return `${r.ataques_testados ?? "?"} ataques testados · ${ok} viraram teste`;
  return `${r.achados.length} ${r.achados.length === 1 ? "achado" : "achados"} · ${ok} de ${r.propostas.length} testes aprovados`;
}

function Historico({ rodadas }: { rodadas: Rodada[] }) {
  const titulo = (r: Rodada) => r.agente === "dev" ? (r.modo === "prompt" ? "ajuste no prompt do J1" : "regras no guardrail")
    : r.agente === "sec" ? "ataques ao guardrail" : "leitura dos traces";
  return (
    <details className="eng-historico">
      <summary>
        <span><Eye size={16} /> Histórico: todas as {rodadas.length} rodadas, inclusive as recusadas</span>
        <ChevronDown size={16} />
      </summary>
      <ol>
        {rodadas.map((r) => {
          const { nome, icone: Icone, cor } = AGENTE[r.agente];
          const [rotulo, tom] = STATUS_RODADA[r.status] || [r.status, "neutro"];
          return (
            <li key={r.arquivo} style={{ "--cor": cor } as React.CSSProperties}>
              <span className="eng-hist-ponto"><Icone size={14} /></span>
              <div className="eng-hist-texto">
                <b>{nome} · {titulo(r)}</b>
                <small>{resultado(r)}</small>
              </div>
              <Etiqueta tom={tom}>{rotulo}</Etiqueta>
              <time>{fmtData(r.gerado_em, true)}</time>
              {r.caso_id ? <button className="link" onClick={() => ir(`/casos/${r.caso_id}`)}>ver o caso</button> : <span />}
            </li>
          );
        })}
      </ol>
    </details>
  );
}
