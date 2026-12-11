// Ilustração viva do caso: cada etapa acende conforme os eventos chegam do registro.
// Nada aqui é inventado: o estado de cada etapa vem só dos eventos gravados.
import { useEffect, useState } from "react";
import {
  Activity, BookOpenText, Brain, Briefcase, CircleCheck, CircleX, ClipboardCheck, Eye, FolderKanban, Gauge, GitBranch, Hand,
  History, Inbox, ListOrdered, MessageSquare, Package, Route, Scale, Search, Send, ShieldAlert, ShieldCheck, Star, Store,
  Truck, UserRound, Users, Workflow, Wrench, type LucideIcon,
} from "lucide-react";
import type { Evento } from "./api";
import { ATORES, Avatar, faixa, movimentoReduzido, type Ator } from "./ui";

// ---- ferramentas: ícone e frase curta ---------------------------------------------------
export const FERRAMENTAS: Record<string, { icone: LucideIcon; rotulo: string; rag?: boolean }> = {
  ler_avaliacao: { icone: MessageSquare, rotulo: "lendo a avaliação" },
  consultar_pedido: { icone: Package, rotulo: "consultando o pedido" },
  historico_do_cliente: { icone: UserRound, rotulo: "histórico do cliente" },
  historico_do_seller: { icone: Store, rotulo: "histórico do seller" },
  score_de_risco: { icone: Gauge, rotulo: "score de risco" },
  acionamentos_do_seller: { icone: History, rotulo: "acionamentos do seller" },
  rastreio_simulado: { icone: Truck, rotulo: "rastreio simulado" },
  contatos_do_caso: { icone: Send, rotulo: "contatos do caso" },
  consultar_politica: { icone: BookOpenText, rotulo: "política (RAG)", rag: true },
  indicadores_de_entrega: { icone: Activity, rotulo: "indicadores de entrega" },
  origem_do_atraso: { icone: Route, rotulo: "origem do atraso" },
  ranking: { icone: ListOrdered, rotulo: "ranking" },
  notas_por_faixa_de_atraso: { icone: Star, rotulo: "notas por atraso" },
  buscar_reclamacoes: { icone: Search, rotulo: "reclamações (RAG)", rag: true },
  resumo_do_registro_de_casos: { icone: FolderKanban, rotulo: "registro de casos" },
  ler_caso_recebido: { icone: Inbox, rotulo: "lendo o caso recebido" },
  competencias_dos_especialistas: { icone: Scale, rotulo: "matriz de competências" },
  ler_respostas_dos_especialistas: { icone: ClipboardCheck, rotulo: "lendo o retorno do especialista" },
};

// modo → nome curto do especialista (o fluxo mostra quem o Executivo escolheu)
export const MODOS_ESPECIALISTA: Record<string, { titulo: string; ator: Ator; sub: string }> = {
  J1: { titulo: "Jornada · J1", ator: "jornada", sub: "analisa e responde" },
  J2: { titulo: "Jornada · J2", ator: "jornada", sub: "avalia avisar o cliente" },
  L1: { titulo: "Logístico · L1", ator: "logistico", sub: "ação com o seller" },
  L3: { titulo: "Logístico · L3", ator: "logistico", sub: "investiga a entrega" },
};
export const ferramenta = (nome: string) => FERRAMENTAS[nome] || { icone: Wrench, rotulo: nome.replace(/_/g, " ") };

// ---- etapas por tipo de caso --------------------------------------------------------------
type Etapa = {
  id: string;
  titulo: string;
  sub: string;
  ator: Ator;
  icone?: LucideIcon;
  casa: (e: Evento) => boolean;
  implicita?: boolean; // passa sem evento próprio (ex.: guardrail aprovado)
  agente?: boolean;
};

const doAgente = (trecho: string) => (e: Evento) =>
  e.ator.includes(trecho) && (e.tipo.startsWith("agente.") || e.tipo.startsWith("ferramenta."));
const tipoEm = (...tipos: string[]) => (e: Evento) => tipos.includes(e.tipo);
const DESFECHO = tipoEm("caso.escalado", "contato.registrado", "caso.bloqueado", "caso.falhou", "simulacao.desfecho_historico", "executivo.redirecionou");
const GUARDA_SAIDA = tipoEm("guardrail.saida_recusada");

const pessoa: Etapa = { id: "pessoa", titulo: "Pessoa", sub: "abre o caso", ator: "humano", casa: tipoEm("caso.aberto") };
const desfecho: Etapa = { id: "desfecho", titulo: "Desfecho", sub: "registro e supervisão", ator: "humano", icone: Hand, casa: DESFECHO };

const doEspecialista = (e: Evento) => ["· J1", "· J2", "· L1", "· L3"].some((m) => e.ator.endsWith(m)) && (e.tipo.startsWith("agente.") || e.tipo.startsWith("ferramenta."));

const ETAPAS: Record<string, Etapa[]> = {
  // todo caso novo: o Executivo é a porta de entrada (docs/07)
  triagem: [
    { id: "chegada", titulo: "Chegada", sub: "fato do histórico", ator: "humano", icone: Inbox, casa: tipoEm("caso.recebido") },
    { id: "regra", titulo: "Regra", sub: "filtro de entrada", ator: "regra", casa: tipoEm("regra.filtro_entrada", "regra.score_de_risco") },
    { id: "e0", titulo: "Executivo · triagem", sub: "natureza, prioridade, quem", ator: "executivo", agente: true, casa: doAgente("· E0") },
    { id: "delegacao", titulo: "Delegação", sub: "Backend valida a matriz", ator: "regra", icone: GitBranch, casa: tipoEm("delegacao.validada", "delegacao.enviada", "delegacao.recusada") },
    { id: "especialista", titulo: "Especialista", sub: "investiga no domínio", ator: "jornada", agente: true, casa: doEspecialista },
    { id: "guarda", titulo: "Guardrails", sub: "política e LGPD", ator: "guardrail", casa: GUARDA_SAIDA, implicita: true },
    { id: "e3", titulo: "Executivo · avaliação", sub: "decide o caso", ator: "executivo", agente: true, casa: doAgente("· E3") },
    desfecho,
  ],
  avaliacao: [
    pessoa,
    { id: "triagem", titulo: "Regra", sub: "triagem nota 1–3", ator: "regra", casa: tipoEm("regra.triagem") },
    { id: "j1", titulo: "Jornada · J1", sub: "classifica e responde", ator: "jornada", agente: true, casa: doAgente("· J1") },
    { id: "guarda", titulo: "Guardrails", sub: "política e LGPD", ator: "guardrail", casa: GUARDA_SAIDA, implicita: true },
    desfecho,
  ],
  pedido: [
    pessoa,
    { id: "score", titulo: "Regra", sub: "score de risco", ator: "regra", icone: Gauge, casa: tipoEm("regra.score_de_risco") },
    { id: "l1", titulo: "Logístico · L1", sub: "decide a ação", ator: "logistico", agente: true, casa: doAgente("· L1") },
    { id: "guarda", titulo: "Guardrails", sub: "limites de contato", ator: "guardrail", casa: GUARDA_SAIDA, implicita: true },
    { id: "transporte", titulo: "Transporte", sub: "avança a simulação", ator: "regra", icone: Truck, casa: tipoEm("regra.etapa", "humano.avancou_simulacao") },
    { id: "l2", titulo: "Logístico · L2", sub: "estima o atraso", ator: "logistico", agente: true, casa: doAgente("· L2") },
    { id: "j2", titulo: "Jornada · J2", sub: "avisa o cliente", ator: "jornada", agente: true, casa: doAgente("· J2") },
    desfecho,
  ],
  pergunta: [
    pessoa,
    { id: "entrada", titulo: "Guardrail", sub: "escopo e injeção", ator: "guardrail", icone: ShieldAlert, casa: tipoEm("guardrail.escopo", "guardrail.entrada_bloqueada") },
    { id: "e2", titulo: "Executivo · E2", sub: "planeja e delega", ator: "executivo", agente: true, casa: doAgente("· E2") },
    { id: "especialistas", titulo: "Especialistas", sub: "dados + RAG", ator: "jornada", icone: Users, agente: true, casa: doAgente("analista") },
    { id: "guarda", titulo: "Guardrail", sub: "números conferidos", ator: "guardrail", casa: GUARDA_SAIDA, implicita: true },
    { ...desfecho, sub: "resposta à diretoria" },
  ],
  resumo: [
    pessoa,
    { id: "e1", titulo: "Executivo · E1", sub: "lê casos e indicadores", ator: "executivo", agente: true, casa: doAgente("· E1") },
    { id: "guarda", titulo: "Guardrail", sub: "números conferidos", ator: "guardrail", casa: GUARDA_SAIDA, implicita: true },
    { ...desfecho, sub: "3 prioridades" },
  ],
};

export type EstadoEtapa = "espera" | "ativo" | "feito" | "alerta" | "erro" | "pulado";

type Calculo = { etapa: Etapa; estado: EstadoEtapa; eventos: Evento[] };

export function calcularEtapas(tipo: string, eventos: Evento[], ativo: boolean): Calculo[] {
  const triagem = eventos.some((e) => e.tipo === "caso.recebido");
  const modos = eventos.filter((e) => e.tipo === "delegacao.enviada").map((e) => String(e.dados.modo));
  const etapas = (triagem ? ETAPAS.triagem : ETAPAS[tipo] || ETAPAS.avaliacao).map((et) => {
    if (et.id !== "especialista" || !modos.length) return et;
    const ultimo = MODOS_ESPECIALISTA[modos[modos.length - 1]];
    return { ...et, ator: ultimo?.ator || et.ator,
      titulo: modos.map((m) => MODOS_ESPECIALISTA[m]?.titulo || m).join(" → "), sub: ultimo?.sub || et.sub };
  });
  const porEtapa = etapas.map((et) => eventos.filter(et.casa));
  let atual = -1;
  let maximo = -1;
  eventos.forEach((e) => {
    const i = etapas.findIndex((et) => et.casa(e));
    if (i >= 0) {
      atual = i;
      maximo = Math.max(maximo, i);
    }
  });
  const falhou = eventos.some((e) => e.tipo === "caso.falhou");
  const bloqueado = eventos.some((e) => e.tipo === "caso.bloqueado" || e.tipo === "guardrail.entrada_bloqueada");
  return etapas.map((etapa, i) => {
    const evs = porEtapa[i];
    let estado: EstadoEtapa = "espera";
    if (ativo && i === atual) estado = "ativo";
    else if (evs.length) estado = "feito";
    else if (i < maximo) estado = etapa.implicita ? "feito" : "pulado";
    if (estado !== "ativo" && etapa.ator === "guardrail" && evs.some((e) => e.tipo === "guardrail.saida_recusada")) estado = "alerta";
    if (estado !== "ativo" && etapa.id === "delegacao" && evs.some((e) => e.tipo === "delegacao.recusada")) estado = "alerta";
    if (bloqueado && evs.some((e) => e.tipo === "guardrail.entrada_bloqueada" || e.tipo === "caso.bloqueado")) estado = "erro";
    if (falhou && etapa.id === "desfecho" && evs.some((e) => e.tipo === "caso.falhou")) estado = "erro";
    return { etapa, estado, eventos: evs };
  });
}

// Pensar → Agir → Observar: qual fase o último evento do agente indica.
function faseReAct(evs: Evento[]): "pensar" | "agir" | "observar" {
  const ultimo = [...evs].reverse().find((e) => e.tipo.startsWith("ferramenta.") || e.tipo.startsWith("agente."));
  if (!ultimo || ultimo.tipo === "agente.iniciou") return "pensar";
  if (ultimo.tipo === "ferramenta.chamada") return "agir";
  if (ultimo.tipo === "ferramenta.resultado") return "observar";
  return "pensar";
}

function rotuloDesfecho(eventos: Evento[]): { titulo: string; icone: LucideIcon } | null {
  const fim = [...eventos].reverse().find((e) => DESFECHO(e) || e.tipo === "caso.atualizado");
  if (!fim) return null;
  if (fim.tipo === "caso.falhou") return { titulo: "Falha técnica", icone: CircleX };
  if (fim.tipo === "caso.bloqueado") return { titulo: "Bloqueado", icone: ShieldAlert };
  const redirecionou = eventos.find((e) => e.tipo === "executivo.redirecionou");
  if (redirecionou) return { titulo: redirecionou.dados.categoria === "conversa" ? "Conversa" : "Redirecionado", icone: MessageSquare };
  const escalado = eventos.find((e) => e.tipo === "caso.escalado");
  if (escalado) return { titulo: `Com ${escalado.dados.responsavel}`, icone: Hand };
  if (eventos.some((e) => e.tipo === "contato.registrado")) return { titulo: "Mensagem registrada", icone: Send };
  return { titulo: "Concluído", icone: CircleCheck };
}

function No({ calc, todos }: { calc: Calculo; todos: Evento[] }) {
  const { etapa, estado, eventos } = calc;
  const fim = etapa.id === "desfecho" ? rotuloDesfecho(todos) : null;
  const Icone = fim?.icone || etapa.icone || ATORES[etapa.ator].icone;
  const ferramentas = eventos.filter((e) => e.tipo === "ferramenta.chamada");
  const ultima = ferramentas[ferramentas.length - 1];
  const fase = etapa.agente ? faseReAct(eventos) : null;
  const Ultima = ultima ? ferramenta(ultima.dados.ferramenta).icone : null;
  return (
    <div className={`no ${estado} c-${etapa.ator}`} aria-label={`${etapa.titulo}: ${estado}`}>
      <div className="no-circulo">
        {estado === "ativo" && <span className="no-onda" aria-hidden />}
        <Icone size={22} strokeWidth={1.8} />
        {estado === "feito" && <span className="no-selo ok"><CircleCheck size={14} strokeWidth={2.6} /></span>}
        {estado === "alerta" && <span className="no-selo alerta" title={etapa.id === "delegacao" ? "o Backend recusou uma delegação" : "o guardrail pediu correção"}>{eventos.filter((e) => e.tipo === "guardrail.saida_recusada" || e.tipo === "delegacao.recusada").length}</span>}
        {estado === "erro" && <span className="no-selo erro"><CircleX size={14} strokeWidth={2.6} /></span>}
        {ferramentas.length > 0 && <span className="no-contador" title="ferramentas chamadas">{ferramentas.length}</span>}
      </div>
      <strong>{fim && estado !== "espera" ? fim.titulo : etapa.titulo}</strong>
      <small>{etapa.sub}</small>
      {etapa.agente && estado === "ativo" && (
        <div className="react-mini" aria-hidden>
          <span className={fase === "pensar" ? "on" : ""}><Brain size={12} /></span>
          <span className={fase === "agir" ? "on" : ""}><Wrench size={12} /></span>
          <span className={fase === "observar" ? "on" : ""}><Eye size={12} /></span>
        </div>
      )}
      {etapa.agente && estado === "ativo" && ultima && Ultima && (
        <span className="no-ferramenta" key={ultima.seq}>
          <Ultima size={12} /> {ferramenta(ultima.dados.ferramenta).rotulo}
        </span>
      )}
    </div>
  );
}

export function FluxoVivo({ tipo, eventos, ativo }: { tipo: string; eventos: Evento[]; ativo: boolean }) {
  const calc = calcularEtapas(tipo, eventos, ativo);
  return (
    <div className="fluxo" role="list" aria-label="Fluxo do caso">
      {calc.map((c, i) => (
        <div className="fluxo-passo" role="listitem" key={c.etapa.id}>
          {i > 0 && <div className={`conector ${calc[i].estado}`} aria-hidden><span /></div>}
          <No calc={c} todos={eventos} />
        </div>
      ))}
    </div>
  );
}

const MODOS_DESTINO: Record<string, string> = { jornada: "Jornada do Cliente", logistico: "Logístico" };
export const DECISOES: Record<string, string> = {
  resolver: "resolver", nova_delegacao: "delegar ao outro especialista", encaminhar_humano: "encaminhar a uma pessoa",
  encerrar_sem_acao: "encerrar sem ação",
};

// ---- "agora": o que está acontecendo, em uma linha ilustrada ---------------------------
function fraseDe(e: Evento): { icone: LucideIcon; texto: string; detalhe?: string } {
  const d = e.dados || {};
  const quem = faixa(e.ator);
  const nome = ["jornada", "logistico", "executivo"].includes(quem) ? e.ator : ATORES[quem].nome;
  switch (e.tipo) {
    case "caso.aberto": return { icone: UserRound, texto: "Caso aberto" };
    case "caso.recebido": return { icone: Inbox, texto: d.origem === "reproducao_historica" ? "Caso chegou (dia de trabalho simulado)" : "Caso recebido", detalhe: `fato do histórico em ${new Date(d.data_historica).toLocaleDateString("pt-BR")}` };
    case "regra.filtro_entrada": return { icone: Workflow, texto: "Regra de entrada aplicada", detalhe: d.decisao };
    case "executivo.triagem": return { icone: Briefcase, texto: `Executivo decidiu: ${MODOS_DESTINO[d.destinatario] || d.destinatario} investiga`, detalhe: `${String(d.natureza).replace(/_/g, " ")} · prioridade ${d.prioridade}` };
    case "delegacao.validada": return { icone: ShieldCheck, texto: "Backend validou a delegação", detalhe: `matriz de competências ${d.competencias_versao}` };
    case "delegacao.enviada": return { icone: GitBranch, texto: `Delegado ao ${MODOS_ESPECIALISTA[d.modo]?.titulo || d.destinatario}`, detalhe: d.objetivo };
    case "delegacao.recusada": return { icone: ShieldAlert, texto: "Backend recusou a delegação", detalhe: (d.motivos || [])[0] };
    case "especialista.respondeu": return { icone: ClipboardCheck, texto: `Especialista devolveu ${(d.evidencias || []).length} evidência(s)`, detalhe: d.exige_humano ? "a política exige decisão humana" : undefined };
    case "executivo.avaliacao": return { icone: Briefcase, texto: `Executivo avaliou: ${DECISOES[d.decisao] || d.decisao}`, detalhe: d.resumo };
    case "regra.triagem": return { icone: Workflow, texto: "Regra fez a triagem" };
    case "regra.score_de_risco": return { icone: Gauge, texto: `Score de risco: ${d.nivel}` };
    case "agente.iniciou": return { icone: Brain, texto: `${nome} começou a pensar` };
    case "ferramenta.chamada": {
      const f = ferramenta(d.ferramenta);
      return { icone: f.icone, texto: `${nome} · ${f.rotulo}`, detalhe: d.intencao };
    }
    case "ferramenta.resultado": return { icone: Eye, texto: `${nome} observou ${ferramenta(d.ferramenta).rotulo}`, detalhe: `${d.duracao_ms} ms` };
    case "agente.delegou": return { icone: Users, texto: `Delegou para ${d.para}`, detalhe: d.pergunta };
    case "agente.respondeu": return { icone: MessageSquare, texto: `${nome} entregou a resposta` };
    case "guardrail.saida_recusada": return { icone: ShieldAlert, texto: "Guardrail pediu correção", detalhe: (d.motivos || [])[0] };
    case "guardrail.entrada_bloqueada": return { icone: ShieldAlert, texto: "Entrada bloqueada antes do modelo", detalhe: (d.motivos || [])[0] };
    case "guardrail.escopo": return { icone: ShieldCheck, texto: d.categoria === "conversa" ? "Classificada como conversa" : d.dentro ? "Pergunta sobre a operação" : "Assunto fora do escopo", detalhe: d.motivo };
    case "executivo.redirecionou": return { icone: MessageSquare, texto: d.categoria === "conversa" ? "Executivo respondeu a conversa" : "Executivo redirecionou o assunto", detalhe: "resposta padrão, sem acionar agentes" };
    case "caso.escalado": return { icone: Hand, texto: `Encaminhado para ${d.responsavel}` };
    case "contato.registrado": return { icone: Send, texto: `Mensagem registrada para o ${d.parte}`, detalhe: "simulado, nada é enviado" };
    case "caso.falhou": return { icone: CircleX, texto: "Falha técnica", detalhe: d.motivo };
    case "caso.bloqueado": return { icone: ShieldAlert, texto: "Caso bloqueado" };
    case "execucao.custo": return { icone: Activity, texto: "Custo registrado" };
    case "caso.atualizado": {
      const rotulos: Record<string, string> = {
        concluido: "Caso concluído", aguardando_humano: "Aguardando decisão humana", em_andamento: "Caso em andamento",
      };
      return { icone: d.status === "concluido" ? CircleCheck : Hand, texto: rotulos[d.status] || `Caso ${String(d.status).replace(/_/g, " ")}`, detalhe: d.decisao || (d.proxima_etapa && `próxima etapa: ${d.proxima_etapa}`) };
    }
    case "humano.decidiu": return { icone: Hand, texto: `Decisão humana: ${d.decisao}`, detalhe: d.nota };
    case "humano.avancou_simulacao": return { icone: Truck, texto: `Simulação avançou para ${d.etapa}` };
    case "regra.etapa": return { icone: Workflow, texto: `Regra: etapa de ${d.etapa}` };
    case "simulacao.desfecho_historico": return { icone: BookOpenText, texto: "Comparado com o que aconteceu de fato" };
    case "regra.contato_duplicado_bloqueado": return { icone: ShieldCheck, texto: `Contato duplicado com o ${d.parte} bloqueado` };
    case "regra.encaminhamento_consolidado": return { icone: ShieldCheck, texto: `Parecer do Executivo anexado à pendência de ${(d.responsaveis || []).join(", ")}` };
    case "orcamento.esgotado": return { icone: ShieldAlert, texto: "Orçamento atingido: execução não iniciada" };
    default: return { icone: Activity, texto: e.tipo };
  }
}

export function Agora({ eventos, ativo }: { eventos: Evento[]; ativo: boolean }) {
  const relevante = [...eventos].reverse().find((e) => e.tipo !== "execucao.custo");
  if (!relevante) return null;
  const f = fraseDe(relevante);
  const Icone = f.icone;
  return (
    <div className={`agora${ativo ? " vivo" : ""}`} key={relevante.seq} aria-live="polite">
      <span className="agora-icone"><Icone size={18} strokeWidth={1.9} /></span>
      <div>
        <strong>{f.texto}</strong>
        {f.detalhe && <span>{f.detalhe}</span>}
      </div>
      {ativo && <span className="digitando" aria-hidden><i /><i /><i /></span>}
    </div>
  );
}

// ---- demonstração em loop (painel inicial) ----------------------------------------------
const DEMO: { ator: Ator; titulo: string; sub: string; icone?: LucideIcon }[] = [
  { ator: "humano", titulo: "Chegada", sub: "fato do histórico", icone: Inbox },
  { ator: "executivo", titulo: "Executivo", sub: "triagem e delegação" },
  { ator: "jornada", titulo: "Especialistas", sub: "ReAct + RAG", icone: Users },
  { ator: "guardrail", titulo: "Guardrails", sub: "política e LGPD" },
  { ator: "humano", titulo: "Supervisão", sub: "decisão humana", icone: Hand },
];

export function FluxoDemonstracao() {
  const [passo, setPasso] = useState(movimentoReduzido() ? DEMO.length : 0);
  useEffect(() => {
    if (movimentoReduzido()) return;
    const t = setInterval(() => setPasso((p) => (p + 1) % (DEMO.length + 2)), 1500);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="fluxo demo" aria-hidden>
      {DEMO.map((d, i) => {
        const estado: EstadoEtapa = i < passo ? "feito" : i === passo ? "ativo" : "espera";
        const Icone = d.icone || ATORES[d.ator].icone;
        return (
          <div className="fluxo-passo" key={d.titulo}>
            {i > 0 && <div className={`conector ${estado}`}><span /></div>}
            <div className={`no ${estado} c-${d.ator}`}>
              <div className="no-circulo">
                {estado === "ativo" && <span className="no-onda" />}
                <Icone size={22} strokeWidth={1.8} />
              </div>
              <strong>{d.titulo}</strong>
              <small>{d.sub}</small>
            </div>
          </div>
        );
      })}
    </div>
  );
}

// ---- decolagem: ilustração enquanto o caso é criado ---------------------------------------
export function Decolagem({ ator, texto }: { ator: Ator; texto: string }) {
  return (
    <div className="decolagem" role="status" aria-live="assertive">
      <div className="decolagem-cartao">
        <div className="orbita">
          <span className="orbita-anel" />
          <span className="orbita-anel dois" />
          <span className="orbita-ponto" />
          <Avatar ator={ator} tamanho={64} vivo />
        </div>
        <strong>{texto}</strong>
        <span className="mudo">acordando o {ATORES[ator].nome}</span>
      </div>
    </div>
  );
}
