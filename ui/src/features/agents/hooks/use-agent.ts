"use client";

import { useCallback, useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/shared/api";
import { useOrganizationApiBase } from "@/features/organizations/hooks/use-organization-api-base";

import { Agent, AgentSchema } from "../schemas";
import { agentsKey } from "../utils";
import { AGENT_REFRESH_INTERVAL_MS } from "./use-agent-health";

// Managed updates and unverified integration changes need quicker feedback.
const UPDATE_POLL_INTERVAL_MS = 5_000;

export function useAgent(agentId: string) {
  const orgApiBase = useOrganizationApiBase();
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: agentsKey.detail(agentId),
    queryFn: async () => {
      const response = await api.get<Agent>(`${orgApiBase}/agents/${agentId}`, {
        schema: AgentSchema,
      });
      return response.data;
    },
    enabled: !!agentId,
    refetchOnWindowFocus: true,
    refetchInterval: ({ state: { data, error } }) => {
      if (error) return false;
      if (data?.updateInProgress || (data?.status === "RUNNING" && data.secrets?.some(
        (secret) => secret.isolation?.generation != null && secret.isolation.applied == null,
      ))) return UPDATE_POLL_INTERVAL_MS;
      // Keep reading even when stopped: it can be started from another tab or the API.
      return AGENT_REFRESH_INTERVAL_MS;
    },
  });

  const status = query.data?.status;
  const updateInProgress = query.data?.updateInProgress ?? false;
  const previous = useRef({ agentId, status, updateInProgress });
  useEffect(() => {
    const before = previous.current;
    previous.current = { agentId, status, updateInProgress };
    if (before.agentId !== agentId || !before.status || !status) return;

    const updateEnded = before.updateInProgress && !updateInProgress;
    // The page and its navigation can both observe this Agent. Reuse in-flight refetches.
    const options = { cancelRefetch: false };
    if (updateEnded) {
      void queryClient.invalidateQueries({ queryKey: agentsKey.restorePoints(agentId) }, options);
    }
    if (before.status !== status || updateEnded) {
      void queryClient.invalidateQueries({ queryKey: agentsKey.health(agentId) }, options);
      void queryClient.invalidateQueries({ queryKey: agentsKey.lists() }, options);
    }
  }, [agentId, queryClient, status, updateInProgress]);

  return {
    agent: query.data,
    isLoading: query.isPending,
    error: query.error,
    refetch: query.refetch,
  };
}

/**
 * Reads the Agent now rather than relying on the last poll. Anything sending the Agent's own
 * state back to the server must build that request from a current read or be rejected as stale.
 */
export function useFetchAgent() {
  const queryClient = useQueryClient();
  const orgApiBase = useOrganizationApiBase();

  return useCallback(
    async (agentId: string) => {
      const response = await api.get<Agent>(`${orgApiBase}/agents/${agentId}`, {
        schema: AgentSchema,
      });
      queryClient.setQueryData(agentsKey.detail(agentId), response.data);
      return response.data;
    },
    [orgApiBase, queryClient],
  );
}
