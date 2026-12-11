import { useState } from "react";
import { Brain, ChevronRight, Eye, Wrench } from "lucide-react";
import type { Evento } from "./api";
import { DECISOES, ferramenta, MODOS_ESPECIALISTA } from "./Fluxo";
import { BotaoPrevia, previaDoCaso } from "./previa";
import { ATORES, faixa, fmtData, fmtNum, fmtUsd, Json, semSublinhado } from "./ui";

function Detalhe({ titulo, valor }: { titulo: string; valor: unknown }) {
  const [aberto, setAberto] = useState(false);
  return (
    <div className={`detalhe${aberto ? " aberto" : ""}`}>
      <button className="link" onClick={() => setAberto(!aberto)} aria-expanded={aberto}>
        <ChevronRight size={14} className="seta" /> {titulo}
      </button>
      {aberto && <Json valor={valor} />}
    </div>
  );
}

function argumentosCurtos(args: Record<string, any> = {}) {
  return Object.entries(args)
    .filter(([, v]) => v !== null && v !== undefined && v !== "")
    .map(([k, v]) => `${k}=${typeof v === "string" ? `"${v}"` : JSON.stringify(v)}`)
    .join(", ");
}

const Lista = ({ itens }: { itens?: string[] }) => <ul>{(itens || []).map((m) => <li key={m}>{m}</li>)}</ul>;

function Conteudo({ e, casoId }: { e: Evento; casoId?: string }) {
  const d = e.dados || {};
  switch (e.tipo) {
    case "caso.aberto":
      return (
        <>
          <b>Caso aberto</b> {d.pergunta ? <q>{d.pergunta}</q> : d.referencia && <code>{d.referencia}</code>}
          {d.simulacao && <p className="simulacao">Simulação · {d.simulacao}</p>}
        </>
      );
    case "regra.triagem":
    case "regra.etapa":
      return (
        <>
          <b>Regra determinística</b> {d.decisao || d.etapa}
          {d.simulacao && <p className="simulacao">Simulação · {d.simulacao}</p>}
        </>
      );
    case "regra.score_de_risco":
      return <><b>Score de risco por regra: {d.nivel}</b> ({d.pontos} ponto(s))<Lista itens={d.criterios} /></>;
    case "agente.iniciou":
      return <><b>Agente iniciou</b> <span className="mudo">modelo {d.modelo}</span></>;
    case "ferramenta.chamada": {
      const f = ferramenta(d.ferramenta);
      const Icone = f.icone;
      return (
        <div className="react-par">
          <div className="react pensar"><span><Brain size={13} /> Pensar</span><p>{d.intencao || "—"}</p></div>
          <div className="react agir">
            <span><Wrench size={13} /> Agir</span>
            <p><Icone size={14} className="ico-ferramenta" /> <code>{d.ferramenta}({argumentosCurtos(d.argumentos)})</code>{f.rag && <em className="rag">RAG</em>}</p>
          </div>
        </div>
      );
    }
    case "ferramenta.resultado":
      return (
        <div className="react observar">
          <span><Eye size={13} /> Observar</span>
          <p><code>{d.ferramenta}</code> respondeu em {d.duracao_ms} ms</p>
          <Detalhe titulo="ver dados retornados" valor={d.resultado} />
        </div>
      );
    case "ferramenta.erro":
    case "ferramenta.negada":
      return <><b>Ferramenta {d.ferramenta} recusada</b>: {d.erro || d.motivo}</>;
    case "agente.delegou":
      return <><b>Delegou</b> → {d.para}{d.pergunta && <q>{d.pergunta}</q>}{d.contexto && <p>{d.contexto}</p>}</>;
    case "agente.respondeu":
      return <><b>Resposta estruturada</b><Detalhe titulo="ver saída completa" valor={d.saida} /></>;
    case "guardrail.saida_recusada":
      return <><b>Saída recusada{d.tentativa ? ` (tentativa ${d.tentativa})` : ""}</b>: o agente recebe os motivos e se corrige<Lista itens={d.motivos} /></>;
    case "guardrail.entrada_bloqueada":
      return <><b>Entrada bloqueada antes do modelo</b><Lista itens={d.motivos} /></>;
    case "guardrail.escopo":
      return <><b>Classificador de escopo:</b> {d.categoria === "conversa" ? "conversa" : d.dentro ? "pergunta sobre a operação" : "fora do escopo"} {d.motivo && `· ${d.motivo}`}</>;
    case "executivo.redirecionou":
      return (
        <>
          <b>{d.categoria === "conversa" ? "Respondeu a conversa" : "Redirecionou o assunto"}</b> <span className="mudo">· resposta padrão, sem acionar agentes</span>
          <p className="mudo">{d.resposta}</p>
        </>
      );
    case "caso.recebido":
      return (
        <>
          <b>Caso recebido</b> <code>{d.referencia}</code> <span className="mudo">· fato do histórico em {fmtData(d.data_historica, true)}</span>
          {d.simulacao && <p className="simulacao">Simulação · {d.simulacao}</p>}
        </>
      );
    case "regra.filtro_entrada":
      return <><b>Regra de entrada</b> {d.decisao}</>;
    case "executivo.triagem":
      return (
        <>
          <b>Triagem: {d.destinatario === "jornada" ? "Jornada do Cliente" : "Logístico"} investiga</b>
          <span className="mudo"> · {semSublinhado(d.natureza)} · prioridade {d.prioridade} · confiança {d.confianca}</span>
          <p>{d.justificativa}</p>
          {d.sinais?.length > 0 && <Lista itens={d.sinais} />}
          <Detalhe titulo="solicitação ao especialista" valor={{ objetivo: d.objetivo, pergunta: d.pergunta }} />
        </>
      );
    case "delegacao.validada":
      return <><b>Delegação validada</b> <span className="mudo">· {MODOS_ESPECIALISTA[d.modo]?.titulo || d.destinatario} · {semSublinhado(d.natureza)} · matriz {d.competencias_versao}</span></>;
    case "delegacao.enviada":
      return <><b>Delegado ao {MODOS_ESPECIALISTA[d.modo]?.titulo || d.destinatario}</b> <span className="mudo">· {d.ordem}ª delegação</span><p>{d.objetivo}</p></>;
    case "delegacao.recusada":
      return <><b>Delegação recusada pelo Backend</b>{d.consequencia && <span className="mudo"> · {d.consequencia}</span>}<Lista itens={d.motivos} /></>;
    case "especialista.respondeu":
      return (
        <>
          <b>Especialista devolveu {(d.evidencias || []).length} evidência(s)</b>
          {d.exige_humano && <span className="mudo"> · a política exige decisão humana</span>}
          <p className="mudo">{(d.evidencias || []).join(" · ")}</p>
        </>
      );
    case "executivo.avaliacao":
      return (
        <>
          <b>Avaliação: {DECISOES[d.decisao] || d.decisao}{d.quem_decide ? ` · ${d.quem_decide}` : ""}</b>
          <span className="mudo"> · evidências {d.evidencias_suficientes ? "suficientes" : "insuficientes"}</span>
          <p>{d.resumo}</p>
        </>
      );
    case "execucao.custo":
      return (
        <span className="mudo">
          {d.agente} · {d.modelo} · {d.chamadas_llm} chamada(s) · {fmtNum(d.tokens_entrada, 0)} + {fmtNum(d.tokens_saida, 0)} tokens ·{" "}
          {fmtUsd(d.custo_usd_estimado, 5)} · {d.status}
        </span>
      );
    case "orcamento.esgotado":
      return <b>Orçamento de US$ {d.limite_usd} atingido: execução não iniciada</b>;
    case "caso.escalado":
      return <><b>Encaminhado para {d.responsavel}</b>: {d.motivo}
        {casoId && <div><BotaoPrevia dados={{ parte: "equipe", responsavel: d.responsavel, assunto: "Caso encaminhado", mensagem: d.motivo, em: e.em, casoId }} /></div>}</>;
    case "contato.registrado":
      return <><b>Mensagem enviada ao {d.parte}</b> <span className="mudo">(canal simulado{d.editada ? "; texto editado por uma pessoa" : ""})</span>
        {casoId && (d.parte === "cliente" || d.parte === "seller") && <div><BotaoPrevia rotulo={d.parte === "seller" ? "ver como o seller recebeu" : "ver o e-mail do cliente"} carregar={() => previaDoCaso(casoId, d.parte)} /></div>}</>;
    case "regra.contato_duplicado_bloqueado":
      return <b>Regra: o {d.parte} já foi contatado neste caso; nova mensagem bloqueada</b>;
    case "regra.encaminhamento_consolidado":
      return <><b>Regra: uma pessoa por caso</b>: o Executivo sugeriu {d.sugerido}, mas a política já exige {(d.responsaveis || []).join(", ")}; o parecer dele foi anexado a essa pendência</>;
    case "simulacao.desfecho_historico":
      return (
        <div className="desfecho">
          <b>O que aconteceu de fato (histórico)</b>
          <p>
            Entregue em {String(d.entregue_em || "—").slice(0, 10)} · prometido para {String(d.prometido_para || "—").slice(0, 10)} ·{" "}
            {d.dias_de_atraso_real > 0 ? `${d.dias_de_atraso_real} dia(s) de atraso` : "sem atraso"}
          </p>
        </div>
      );
    case "humano.decidiu":
      return <><b>Decisão humana: {d.decisao}</b>{d.nota && ` · ${d.nota}`}</>;
    case "humano.avancou_simulacao":
      return <b>Avançou a simulação para a etapa de {d.etapa}</b>;
    case "caso.atualizado":
      return <><b>Caso {String(d.status).replace("_", " ")}</b>{d.decisao && ` · ${d.decisao}`}{d.proxima_etapa && ` · próxima etapa: ${d.proxima_etapa}`}</>;
    case "caso.falhou":
      return <><b>Falha técnica</b> ({d.motivo}): {d.orientacao}</>;
    case "caso.bloqueado":
      return <><b>Caso bloqueado</b><Lista itens={d.motivos} /></>;
    default:
      return <><b>{e.tipo}</b><Detalhe titulo="dados" valor={d} /></>;
  }
}

export function LinhaDoTempo({ eventos, mostrarCustos = true, casoId }: { eventos: Evento[]; mostrarCustos?: boolean; casoId?: string }) {
  const visiveis = mostrarCustos ? eventos : eventos.filter((e) => e.tipo !== "execucao.custo");
  return (
    <ol className="linha">
      {visiveis.map((e) => {
        const f = faixa(e.ator);
        const Icone = ATORES[f].icone;
        const nome = ["jornada", "logistico", "executivo"].includes(f)
          ? e.ator
          : f === "humano" ? e.ator.replace("humano:", "Pessoa · ") : ATORES[f].nome;
        return (
          <li key={e.seq} className={`evento c-${f} ${e.tipo.replace(/\./g, "-")}`}>
            <span className="marcador"><Icone size={13} strokeWidth={2} /></span>
            <div className="cabeca">
              <span className="ator">{nome}</span>
              <time>{new Date(e.em).toLocaleTimeString("pt-BR")}</time>
            </div>
            <div className="corpo"><Conteudo e={e} casoId={casoId} /></div>
          </li>
        );
      })}
    </ol>
  );
}
