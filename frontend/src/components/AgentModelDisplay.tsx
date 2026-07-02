interface AgentModelDisplayProps {
  agentsUsed: string[]
  modelsUsed: Record<string, string>
}

export function AgentModelDisplay({
  agentsUsed,
  modelsUsed,
}: AgentModelDisplayProps) {
  if (agentsUsed.length === 0 && Object.keys(modelsUsed).length === 0) {
    return null
  }

  return (
    <div className="agent-model-display" data-testid="agent-model-display">
      {agentsUsed.length > 0 && (
        <div className="agents-section" data-testid="agents-section">
          <span className="label">Agents: </span>
          {agentsUsed.map((agent) => (
            <span key={agent} className="agent-badge" data-testid="agent-badge">
              {agent}
            </span>
          ))}
        </div>
      )}
      {Object.keys(modelsUsed).length > 0 && (
        <div className="models-section" data-testid="models-section">
          <span className="label">Models: </span>
          {Object.entries(modelsUsed).map(([agent, model]) => (
            <span key={agent} className="model-entry" data-testid="model-entry">
              {agent}: {model}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
