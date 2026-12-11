// Vocabulário de negócio compartilhado pelas telas: assuntos legíveis, nomes curtos e frases.
// ---- vocabulário de negócio ------------------------------------------------------------
export const NATUREZA: Record<string, string> = {
  atraso_na_entrega: "Atraso na entrega",
  nao_recebimento: "Não recebeu",
  pedido_incompleto: "Pedido incompleto",
  produto_errado_ou_diferente: "Produto errado",
  defeito_ou_qualidade: "Defeito",
  atendimento: "Atendimento",
  risco_de_postagem: "Seller atrasou a postagem",
  transporte: "Parado no transporte",
  outro: "Outro assunto",
};
export const assunto = (natureza?: string | null, titulo?: string) =>
  natureza ? NATUREZA[natureza] || natureza.replace(/_/g, " ") : titulo || "Caso";
export const origem = (titulo?: string) => (titulo || "").replace(/^Avaliação /, "").replace(/^Pedido /, "pedido ");
export const FILA_CURTA: Record<string, string> = { CX: "CX", "Gestor de contas": "Contas", "Gestão de operações": "Gestão" };
export const PARTE: Record<string, string> = { cliente: "cliente", seller: "seller" };

export function haQuanto(s: string) {
  const m = Math.max(0, Math.round((Date.now() - new Date(s).getTime()) / 60000));
  if (m < 1) return "agora";
  if (m < 60) return `há ${m} min`;
  const h = Math.floor(m / 60);
  return h < 24 ? `há ${h}h` : `há ${Math.floor(h / 24)}d`;
}
export const pedidoDe = (titulo?: string) => (titulo || "").match(/[0-9a-f]{8}/)?.[0];
export const REDATOR: Record<string, string> = { J1: "Especialista em atendimento", J2: "Especialista em atendimento", L1: "Especialista em logística", L3: "Especialista em logística" };
export const primeiraFrase = (t?: string) => {
  const s = (t || "").trim().replace(/\b([0-9a-f]{8})[0-9a-f]{12,24}\b/g, "$1"); // ids longos (o modelo às vezes os corta) viram curtos
  const i = s.search(/[.!?](\s|$)/);
  return i > 20 ? s.slice(0, i + 1) : s;
};

