export interface SourceCitation {
  doc_id: string
  file_name: string
  page: number | null
  section: string | null
  snippet: string
}

export interface TokenUsage {
  input: number
  output: number
  total: number
}

export interface ChatResponse {
  session_id: string
  answer: string
  intent: string
  citations: SourceCitation[]
  disclaimer: string | null
  agents_used: string[]
  models_used: Record<string, string>
  tokens: TokenUsage
}

export interface ConsultationReport {
  session_id: string
  questions: string[]
  advice_points: string[]
  citations: SourceCitation[]
  disclaimer: string
}

export interface Message {
  id: string
  role: 'user' | 'system'
  content: string
  citations?: SourceCitation[]
  agents_used?: string[]
  models_used?: Record<string, string>
  tokens?: TokenUsage
}

export interface KnowledgeDocument {
  doc_id: string
  file_name: string
}

export interface KnowledgeStatus {
  documents: KnowledgeDocument[]
}

export interface ApiError {
  error: string
  message: string
}
