import { render, screen } from '@testing-library/react'
import { describe, it, expect } from 'vitest'
import { AgentModelDisplay } from '../AgentModelDisplay'

describe('AgentModelDisplay', () => {
  it('displays agent names as badges', () => {
    render(
      <AgentModelDisplay
        agentsUsed={['retrieval', 'response']}
        modelsUsed={{}}
      />
    )

    const badges = screen.getAllByTestId('agent-badge')
    expect(badges).toHaveLength(2)
    expect(badges[0]).toHaveTextContent('retrieval')
    expect(badges[1]).toHaveTextContent('response')
  })

  it('displays model information', () => {
    render(
      <AgentModelDisplay
        agentsUsed={[]}
        modelsUsed={{ retrieval: 'gpt-4', response: 'gpt-3.5-turbo' }}
      />
    )

    const entries = screen.getAllByTestId('model-entry')
    expect(entries).toHaveLength(2)
    expect(entries[0]).toHaveTextContent('retrieval: gpt-4')
    expect(entries[1]).toHaveTextContent('response: gpt-3.5-turbo')
  })

  it('displays both agents and models together', () => {
    render(
      <AgentModelDisplay
        agentsUsed={['retrieval']}
        modelsUsed={{ retrieval: 'gpt-4' }}
      />
    )

    expect(screen.getByTestId('agents-section')).toBeInTheDocument()
    expect(screen.getByTestId('models-section')).toBeInTheDocument()
  })

  it('renders nothing when both are empty', () => {
    const { container } = render(
      <AgentModelDisplay agentsUsed={[]} modelsUsed={{}} />
    )
    expect(container).toBeEmptyDOMElement()
  })

  it('matches snapshot', () => {
    const { container } = render(
      <AgentModelDisplay
        agentsUsed={['retrieval', 'response']}
        modelsUsed={{ retrieval: 'gpt-4', response: 'gpt-3.5-turbo' }}
      />
    )
    expect(container).toMatchSnapshot()
  })
})
