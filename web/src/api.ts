// Cliente HTTP da API dos agentes. Mesma origem (/api), sem CORS.
// X-Local-User é a identidade local de demonstração (não é autenticação).

export const usuarioLocal = () => localStorage.getItem("usuario") || "operador";

export class ErroApi extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function chamar<T>(caminho: string, init?: RequestInit): Promise<T> {
  const resposta = await fetch(`/api${caminho}`, {
    ...init,
    headers: { "Content-Type": "application/json", "X-Local-User": usuarioLocal(), ...(init?.headers || {}) },
  });
  if (!resposta.ok) {
    let detalhe = resposta.statusText;
    try {
      const corpo = await resposta.json();
      detalhe = typeof corpo.detail === "string" ? corpo.detail : JSON.stringify(corpo.detail);
    } catch {
      /* corpo não é JSON */
    }
    throw new ErroApi(resposta.status, detalhe);
  }
  return resposta.json() as Promise<T>;
}

export const get = <T,>(caminho: string) => chamar<T>(caminho);
export const post = <T,>(caminho: string, corpo?: unknown) =>
  chamar<T>(caminho, { method: "POST", body: corpo === undefined ? undefined : JSON.stringify(corpo) });

// ---- tipos -----------------------------------------------------------------------
export type Saude = {
  status: string;
  bancos: Record<string, boolean>;
  llm_configurado: boolean;
  modelo: string;
  modelo_guardrail: string;
  embeddings: string;
  orcamento_usd: number;
  gasto_estimado_usd: number | null;
  dados: string;
};

export type Caso = {
  id: string;
  tipo: "avaliacao" | "pedido" | "pergunta" | "resumo" | "engenharia";
  referencia: string | null;
  titulo: string;
  status: string;
  etapa: string | null;
  risco: string | null;
  criado_por: string;
  criado_em: string;
  atualizado_em: string;
  conversa_id?: string | null;
  resultado: Record<string, any> | null;
  custo_usd?: number;
  origem?: "manual" | "reproducao_historica" | "pergunta_diretoria";
  data_historica?: string | null;
  rodada_id?: string | null;
  prioridade?: "alta" | "media" | "baixa" | null;
  natureza?: string | null;
  responsavel_atual?: string | null;
  versao?: number;
};

// AgentRequest: a delegação do Executivo a um especialista (validada pelo Backend)
export type Solicitacao = {
  id: string;
  caso_id: string;
  ordem: number;
  solicitante: string;
  destinatario: "jornada" | "logistico";
  modo: string | null;
  natureza: string;
  prioridade: string | null;
  objetivo: string;
  pergunta: string;
  justificativa: string;
  validacao: { aprovada?: boolean; motivos?: string[]; competencias_versao?: string };
  status: string;
  resposta_id: string | null;
  criada_em: string;
};

// AgentResponse: o retorno do especialista com as evidências (append-only)
export type Resposta = {
  id: string;
  solicitacao_id: string;
  execucao_id: string;
  agente: string;
  modo: string;
  saida: Record<string, any>;
  evidencias: { ferramenta: string; evento_seq: number }[];
  exige_humano: boolean;
  criada_em: string;
};

export type Rodada = {
  id: string;
  inicio_simulado: string;
  relogio: string;
  cursor_ref: string | null;
  limite: number;
  intervalo_s: number;
  processados: number;
  status: "rodando" | "pausada" | "concluida" | "interrompida";
  motivo_fim: string | null;
  criada_por: string;
  criada_em: string;
};

export type Evento = { seq: number; em: string; ator: string; tipo: string; dados: Record<string, any> };

export type Execucao = {
  id: string;
  agente: string;
  modelo: string;
  status: string;
  tokens_entrada: number;
  tokens_saida: number;
  chamadas_llm: number;
  chamadas_ferramenta: number;
  custo_usd: number;
  erro: string | null;
  iniciada_em: string;
  concluida_em: string | null;
  modo?: string | null;
  solicitacao_id?: string | null;
};

export type Contato = { id: number; parte: string; referencia: string; mensagem: string; canal: string; em: string };

export type Aprovacao = {
  id: number;
  caso_id: string;
  responsavel: string;
  motivo: string;
  proposta: Record<string, any>;
  status: string;
  criada_em: string;
  decidida_por: string | null;
  nota: string | null;
  titulo?: string;
  tipo?: string;
};

export type DetalheCaso = {
  caso: Caso;
  execucoes: Execucao[];
  contatos: Contato[];
  aprovacoes: Aprovacao[];
  solicitacoes?: Solicitacao[];
  respostas?: Resposta[];
  rodada?: Rodada | null;
};

export type Modo = {
  codigo: string;
  etapa?: string;
  titulo: string;
  arquivo_prompt: string;
  prompt: string;
  ferramentas: string[];
  formato_saida: string[];
  guardrails: string[];
};
export type Area = "operacao" | "engenharia";
export type FichaAgente = { id: string; area?: Area; nome: string; persona: string; objetivo: string; modos: Modo[] };
