import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { apiFetch, invalidateApiCache } from '../api';

export type DeployMode = 'local' | 'cloud';
export type AccessRole = 'advisor' | 'client';

export interface AccessModeState {
  deployMode: DeployMode;
  serverRole: AccessRole;
  previewClient: boolean;
  isClientView: boolean;
  advisorAuthRequired: boolean;
  canSwitchPreview: boolean;
  loading: boolean;
  refreshAccess: () => Promise<void>;
  setPreviewClient: (next: boolean) => void;
  loginAdvisor: (token: string) => Promise<void>;
  logoutAdvisor: () => Promise<void>;
}

const PREVIEW_KEY = 'astock_client_preview_v1';

function loadPreviewPref(): boolean {
  if (typeof window === 'undefined') return false;
  try {
    return window.localStorage.getItem(PREVIEW_KEY) === '1';
  } catch {
    return false;
  }
}

const DEFAULT_STATE: AccessModeState = {
  deployMode: 'local',
  serverRole: 'advisor',
  previewClient: false,
  isClientView: false,
  advisorAuthRequired: false,
  canSwitchPreview: true,
  loading: false,
  refreshAccess: async () => {},
  setPreviewClient: () => {},
  loginAdvisor: async () => {},
  logoutAdvisor: async () => {},
};

const AccessModeContext = createContext<AccessModeState>(DEFAULT_STATE);

export const AccessModeProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [deployMode, setDeployMode] = useState<DeployMode>('local');
  const [serverRole, setServerRole] = useState<AccessRole>('advisor');
  const [advisorAuthRequired, setAdvisorAuthRequired] = useState<boolean>(false);
  const [canSwitchPreview, setCanSwitchPreview] = useState<boolean>(true);
  const [previewClient, setPreviewClientState] = useState<boolean>(loadPreviewPref);
  const [loading, setLoading] = useState<boolean>(true);

  const applyServerState = useCallback((res: any) => {
    if (!res) return;
    const dm: DeployMode = res.deploy_mode === 'cloud' ? 'cloud' : 'local';
    const role: AccessRole = res.role === 'client' ? 'client' : 'advisor';
    setDeployMode(dm);
    setServerRole(role);
    setAdvisorAuthRequired(Boolean(res.advisor_auth_required));
    setCanSwitchPreview(Boolean(res.can_switch_preview ?? (dm === 'local' || role === 'advisor')));
  }, []);

  const refreshAccess = useCallback(async () => {
    try {
      const res = await apiFetch('/api/access/me');
      applyServerState(res);
    } catch {
      // 后端尚未就绪时保持默认
    } finally {
      setLoading(false);
    }
  }, [applyServerState]);

  useEffect(() => {
    refreshAccess();
  }, [refreshAccess]);

  const setPreviewClient = useCallback((next: boolean) => {
    setPreviewClientState(next);
    try {
      window.localStorage.setItem(PREVIEW_KEY, next ? '1' : '0');
    } catch {
      // ignore
    }
  }, []);

  const loginAdvisor = useCallback(
    async (token: string) => {
      const res = await apiFetch('/api/access/advisor-login', {
        method: 'POST',
        body: JSON.stringify({ token }),
      });
      invalidateApiCache();
      setPreviewClient(false);
      applyServerState(res);
    },
    [applyServerState, setPreviewClient],
  );

  const logoutAdvisor = useCallback(async () => {
    const res = await apiFetch('/api/access/advisor-logout', {
      method: 'POST',
      body: JSON.stringify({}),
    });
    invalidateApiCache();
    applyServerState(res);
  }, [applyServerState]);

  const isClientView = serverRole === 'client' || (canSwitchPreview && previewClient);

  return (
    <AccessModeContext.Provider
      value={{
        deployMode,
        serverRole,
        previewClient,
        isClientView,
        advisorAuthRequired,
        canSwitchPreview,
        loading,
        refreshAccess,
        setPreviewClient,
        loginAdvisor,
        logoutAdvisor,
      }}
    >
      {children}
    </AccessModeContext.Provider>
  );
};

export function useAccessMode(): AccessModeState {
  return useContext(AccessModeContext);
}
