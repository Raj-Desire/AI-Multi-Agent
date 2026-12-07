/**
 * Returns true only for active, non-draft, user/admin-created custom agents.
 * Excludes Platform Agent Templates, inactive agents, and draft agents.
 */
export function isDialableCustomAgent(agent: any): boolean {
  if (!agent) return false;
  if (agent.is_template === true || agent.is_system === true) return false;
  if (String(agent.agent_type || "").toLowerCase() === "template") return false;
  if (String(agent.source || "").toLowerCase() === "platform") return false;

  const status = String(agent.status || "").toLowerCase();
  if (status && status !== "active") return false;
  if (agent.is_draft === true || agent.is_active === false) return false;

  return true;
}

/**
 * True for an agent that is live: not a draft, inactive or archived. Used wherever an agent is picked
 * (Orchestrator specialists, campaigns) so unfinished or switched-off agents never show up as choices.
 */
export function isActiveAgent(agent: any): boolean {
  if (!agent) return false;
  const status = String(agent.status || "").toLowerCase();
  if (status && status !== "active") return false;
  return agent.is_draft !== true && agent.is_active !== false;
}
